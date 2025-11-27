from flask import Flask, render_template, request, redirect, url_for, flash, jsonify
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager, UserMixin, login_user, login_required, logout_user, current_user
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import datetime
import json

app = Flask(__name__)

# /// = relative path, //// = absolute path
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///db.sqlite'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['SECRET_KEY'] = 'your-secret-key-here'  # 用于会话管理和Flash消息

db = SQLAlchemy(app)
login_manager = LoginManager()
login_manager.login_view = 'login'
login_manager.init_app(app)


class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(100), unique=True, nullable=False)
    email = db.Column(db.String(100), unique=True, nullable=False)
    password = db.Column(db.String(200), nullable=False)
    todos = db.relationship('Todo', backref='owner', lazy=True)
    shared_todos = db.relationship('TodoShare', backref='user', lazy=True)


class Todo(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(100), nullable=False)
    complete = db.Column(db.Boolean, default=False)
    deadline = db.Column(db.DateTime, nullable=True)
    priority = db.Column(db.String(10), default='Medium')  # High, Medium, Low
    progress = db.Column(db.Float, default=0.0)  # 0.0 to 100.0
    owner_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    shares = db.relationship('TodoShare', backref='todo', lazy=True, cascade='all, delete-orphan')


class TodoShare(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    todo_id = db.Column(db.Integer, db.ForeignKey('todo.id'), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    can_edit = db.Column(db.Boolean, default=True)
    can_delete = db.Column(db.Boolean, default=False)
    can_share = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    __table_args__ = (db.UniqueConstraint('todo_id', 'user_id', name='_todo_user_uc'),)


@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))


def has_edit_permission(todo):
    """检查用户是否有编辑任务的权限"""
    if todo.owner_id == current_user.id:
        return True
    
    # 检查是否是被共享用户且有编辑权限
    share = TodoShare.query.filter_by(todo_id=todo.id, user_id=current_user.id).first()
    return share is not None and share.can_edit

@app.route("/")
@login_required
def home():
    # 获取当前用户的所有任务（自己创建的和被共享的）
    user_todos = Todo.query.filter_by(owner_id=current_user.id).all()
    shared_todos = Todo.query.join(TodoShare).filter(TodoShare.user_id == current_user.id).all()
    
    # 合并任务并去重
    all_todos = list(set(user_todos + shared_todos))
    
    # 应用智能排序
    sorted_todos = sort_todos(all_todos)
    
    # 获取所有用户用于共享选择
    all_users = User.query.filter(User.id != current_user.id).all()
    
    return render_template("base.html", todo_list=sorted_todos, all_users=all_users, has_edit_permission=has_edit_permission)


@app.route("/add", methods=["POST"])
@login_required
def add():
    title = request.form.get("title")
    deadline_str = request.form.get("deadline")
    priority = request.form.get("priority", "Medium")
    
    # 解析截止日期
    deadline = None
    if deadline_str:
        try:
            deadline = datetime.strptime(deadline_str, '%Y-%m-%dT%H:%M')
        except ValueError:
            flash('Invalid deadline format', 'error')
            return redirect(url_for("home"))
    
    new_todo = Todo(
        title=title, 
        complete=False, 
        deadline=deadline, 
        priority=priority, 
        owner_id=current_user.id
    )
    db.session.add(new_todo)
    db.session.commit()
    flash('Todo added successfully!', 'success')
    return redirect(url_for("home"))


@app.route("/update/<int:todo_id>")
@login_required
def update(todo_id):
    todo = Todo.query.get_or_404(todo_id)
    
    # 检查权限：所有者或被授权的共享用户
    if not has_edit_permission(todo):
        flash('You do not have permission to edit this todo', 'error')
        return redirect(url_for("home"))
    
    todo.complete = not todo.complete
    # 更新进度：完成时进度设为100，未完成时设为0
    todo.progress = 100.0 if todo.complete else 0.0
    db.session.commit()
    flash('Todo updated successfully!', 'success')
    return redirect(url_for("home"))


@app.route("/delete/<int:todo_id>")
@login_required
def delete(todo_id):
    todo = Todo.query.get_or_404(todo_id)
    
    # 检查权限：只有所有者可以删除
    if todo.owner_id != current_user.id:
        flash('You do not have permission to delete this todo', 'error')
        return redirect(url_for("home"))
    
    db.session.delete(todo)
    db.session.commit()
    flash('Todo deleted successfully!', 'success')
    return redirect(url_for("home"))

# 用户认证路由
@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        email = request.form.get('email')
        password = request.form.get('password')
        
        user = User.query.filter_by(email=email).first()
        
        # 检查用户是否存在且密码正确
        if not user or not check_password_hash(user.password, password):
            flash('Please check your login details and try again.', 'error')
            return redirect(url_for('login'))
        
        login_user(user)
        flash('Logged in successfully!', 'success')
        return redirect(url_for('home'))
    
    return render_template('login.html')


@app.route('/signup', methods=['GET', 'POST'])
def signup():
    if request.method == 'POST':
        username = request.form.get('username')
        email = request.form.get('email')
        password = request.form.get('password')
        confirm_password = request.form.get('confirm_password')
        
        # 检查密码是否匹配
        if password != confirm_password:
            flash('Passwords do not match!', 'error')
            return redirect(url_for('signup'))
        
        # 检查用户是否已存在
        user = User.query.filter((User.email == email) | (User.username == username)).first()
        
        if user:
            flash('User already exists!', 'error')
            return redirect(url_for('signup'))
        
        # 创建新用户并加密密码
        new_user = User(
            username=username,
            email=email,
            password=generate_password_hash(password, method='sha256')
        )
        
        db.session.add(new_user)
        db.session.commit()
        
        flash('Account created successfully! Please log in.', 'success')
        return redirect(url_for('login'))
    
    return render_template('signup.html')


@app.route('/logout')
@login_required
def logout():
    logout_user()
    flash('Logged out successfully!', 'success')
    return redirect(url_for('login'))


# 任务共享路由
@app.route('/share/<int:todo_id>', methods=['POST'])
@login_required
def share_todo(todo_id):
    todo = Todo.query.get_or_404(todo_id)
    
    # 检查权限：只有所有者可以共享
    if todo.owner_id != current_user.id:
        flash('You do not have permission to share this todo', 'error')
        return redirect(url_for('home'))
    
    user_id = request.form.get('user_id')
    if not user_id:
        flash('Please select a user to share with', 'error')
        return redirect(url_for('home'))
    
    user_id = int(user_id)
    
    # 检查是否已经共享给该用户
    existing_share = TodoShare.query.filter_by(todo_id=todo_id, user_id=user_id).first()
    if existing_share:
        flash('This todo is already shared with the selected user', 'error')
        return redirect(url_for('home'))
    
    # 创建共享记录
    new_share = TodoShare(
        todo_id=todo_id,
        user_id=user_id,
        can_edit=True,
        can_delete=False,
        can_share=False
    )
    
    db.session.add(new_share)
    db.session.commit()
    
    flash('Todo shared successfully!', 'success')
    return redirect(url_for('home'))


@app.route('/unshare/<int:todo_id>/<int:user_id>')
@login_required
def unshare_todo(todo_id, user_id):
    todo = Todo.query.get_or_404(todo_id)
    
    # 检查权限：只有所有者可以取消共享
    if todo.owner_id != current_user.id:
        flash('You do not have permission to unshare this todo', 'error')
        return redirect(url_for('home'))
    
    share = TodoShare.query.filter_by(todo_id=todo_id, user_id=user_id).first()
    if not share:
        flash('This todo is not shared with the selected user', 'error')
        return redirect(url_for('home'))
    
    db.session.delete(share)
    db.session.commit()
    
    flash('Todo unshared successfully!', 'success')
    return redirect(url_for('home'))


# 更新任务详情路由
@app.route('/edit/<int:todo_id>', methods=['POST'])
@login_required
def edit_todo(todo_id):
    todo = Todo.query.get_or_404(todo_id)
    
    # 检查权限：所有者或被授权的共享用户
    if not has_edit_permission(todo):
        flash('You do not have permission to edit this todo', 'error')
        return redirect(url_for('home'))
    
    title = request.form.get('title')
    deadline_str = request.form.get('deadline')
    priority = request.form.get('priority', 'Medium')
    progress = request.form.get('progress')
    
    if not title:
        flash('Title cannot be empty', 'error')
        return redirect(url_for('home'))
    
    # 更新任务信息
    todo.title = title
    todo.priority = priority
    
    # 更新截止日期
    if deadline_str:
        try:
            todo.deadline = datetime.strptime(deadline_str, '%Y-%m-%dT%H:%M')
        except ValueError:
            flash('Invalid deadline format', 'error')
            return redirect(url_for('home'))
    else:
        todo.deadline = None
    
    # 更新进度
    if progress:
        try:
            progress = float(progress)
            if 0.0 <= progress <= 100.0:
                todo.progress = progress
                # 如果进度达到100%，自动标记为完成
                if progress == 100.0:
                    todo.complete = True
                elif todo.complete:
                    todo.complete = False
            else:
                flash('Progress must be between 0 and 100', 'error')
                return redirect(url_for('home'))
        except ValueError:
            flash('Invalid progress value', 'error')
            return redirect(url_for('home'))
    
    db.session.commit()
    flash('Todo updated successfully!', 'success')
    return redirect(url_for('home'))


# API 路由用于实时排序更新
@app.route('/api/todos/sorted')
@login_required
def get_sorted_todos():
    # 获取当前用户的所有任务（自己创建的和被共享的）
    user_todos = Todo.query.filter_by(owner_id=current_user.id).all()
    shared_todos = Todo.query.join(TodoShare).filter(TodoShare.user_id == current_user.id).all()
    
    # 合并任务并去重
    all_todos = list(set(user_todos + shared_todos))
    
    # 应用智能排序
    sorted_todos = sort_todos(all_todos)
    
    # 转换为 JSON 格式
    todos_data = []
    for todo in sorted_todos:
        # 检查权限
        can_edit = has_edit_permission(todo)
        can_delete = (todo.owner_id == current_user.id)
        can_share = (todo.owner_id == current_user.id)
        
        # 获取共享用户
        shared_users = []
        if can_share:
            shared_users = [{'id': share.user.id, 'username': share.user.username} for share in todo.shares]
        
        todos_data.append({
            'id': todo.id,
            'title': todo.title,
            'complete': todo.complete,
            'deadline': todo.deadline.isoformat() if todo.deadline else None,
            'priority': todo.priority,
            'progress': todo.progress,
            'owner_id': todo.owner_id,
            'owner_username': todo.owner.username,
            'created_at': todo.created_at.isoformat(),
            'updated_at': todo.updated_at.isoformat(),
            'can_edit': can_edit,
            'can_delete': can_delete,
            'can_share': can_share,
            'shared_users': shared_users
        })
    
    return jsonify(todos_data)


# 辅助函数

def sort_todos(todos):
    """智能任务排序引擎"""
    def calculate_weight(todo):
        """计算任务的排序权重"""
        weight = 0.0
        
        # 1. 优先级因素 (权重：40%)
        priority_weights = {'High': 100, 'Medium': 50, 'Low': 25}
        weight += priority_weights.get(todo.priority, 50) * 0.4
        
        # 2. 截止时间因素 (权重：30%)
        if todo.deadline:
            time_diff = todo.deadline - datetime.utcnow()
            days_until_deadline = time_diff.total_seconds() / (24 * 3600)
            
            if days_until_deadline < 0:
                # 已过期任务权重最高
                weight += 100 * 0.3
            elif days_until_deadline < 1:
                # 24小时内到期的任务
                weight += 90 * 0.3
            elif days_until_deadline < 3:
                # 3天内到期的任务
                weight += 70 * 0.3
            elif days_until_deadline < 7:
                # 一周内到期的任务
                weight += 50 * 0.3
            else:
                # 超过一周到期的任务
                weight += (100 - min(days_until_deadline * 2, 90)) * 0.3
        else:
            # 没有截止日期的任务权重较低
            weight += 30 * 0.3
        
        # 3. 完成率因素 (权重：30%)
        # 完成率越低，权重越高（需要优先处理未完成的任务）
        weight += (100 - todo.progress) * 0.3
        
        # 4. 完成状态调整
        if todo.complete:
            # 已完成任务权重降低
            weight *= 0.1
        
        return weight
    
    # 按权重降序排序
    return sorted(todos, key=calculate_weight, reverse=True)


if __name__ == "__main__":
    with app.app_context():
        db.create_all()
    app.run(debug=True, host='0.0.0.0', port=5000)
