from flask import Flask, render_template, request, redirect, url_for, flash
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager, UserMixin, login_user, login_required, logout_user, current_user
from flask_bcrypt import Bcrypt
from datetime import datetime, timedelta
import json

app = Flask(__name__)

# /// = relative path, //// = absolute path
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///db.sqlite'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['SECRET_KEY'] = 'thisisasecretkey'
db = SQLAlchemy(app)
bcrypt = Bcrypt(app)

login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = 'login'


class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(30), unique=True, nullable=False)
    password = db.Column(db.String(100), nullable=False)


class Todo(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(100))
    complete = db.Column(db.Boolean, default=False)
    owner_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    priority = db.Column(db.String(10), default="Medium")
    deadline = db.Column(db.DateTime)
    progress = db.Column(db.Integer, default=0)
    
    owner = db.relationship('User', backref=db.backref('todos', lazy=True))


class TodoShare(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    todo_id = db.Column(db.Integer, db.ForeignKey('todo.id'), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    
    todo = db.relationship('Todo', backref=db.backref('shares', lazy=True))
    user = db.relationship('User', backref=db.backref('shared_todos', lazy=True))

    __table_args__ = (
        db.UniqueConstraint('todo_id', 'user_id', name='_todo_user_uc'),
    )


@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))


@app.template_filter('is_shared')
def is_shared(todo):
    if not current_user.is_authenticated:
        return False
    for share in todo.shares:
        if share.user_id == current_user.id:
            return True
    return False


@app.route('/register', methods=['GET', 'POST'])
def register():
    if current_user.is_authenticated:
        return redirect(url_for('home'))
        
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        
        if User.query.filter_by(username=username).first():
            flash('Username already exists')
            return redirect(url_for('register'))
            
        hashed_password = bcrypt.generate_password_hash(password).decode('utf-8')
        user = User(username=username, password=hashed_password)
        db.session.add(user)
        db.session.commit()
        
        return redirect(url_for('login'))
        
    return render_template('register.html')


@app.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('home'))
        
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        user = User.query.filter_by(username=username).first()
        
        if user and bcrypt.check_password_hash(user.password, password):
            login_user(user)
            return redirect(url_for('home'))
            
        flash('Invalid username or password')
        return redirect(url_for('login'))
        
    return render_template('login.html')


@app.route('/logout')
@login_required
def logout():
    logout_user()
    return redirect(url_for('login'))


@app.route("/")
@login_required
def home():
    # 获取用户所有的任务：自己创建的和共享给自己的
    own_todos = Todo.query.filter_by(owner_id=current_user.id).all()
    shared_todos = Todo.query.join(TodoShare).filter(TodoShare.user_id == current_user.id).all()
    
    # 合并并去重
    todo_dict = {}
    for todo in own_todos + shared_todos:
        todo_dict[todo.id] = todo
    
    todo_list = list(todo_dict.values())
    
    # 应用智能排序
    todo_list = sort_tasks(todo_list)
    
    # 获取所有用户用于共享
    all_users = User.query.filter(User.id != current_user.id).all()
    
    return render_template("base.html", todo_list=todo_list, all_users=all_users)


def sort_tasks(todo_list):
    """
    智能任务排序引擎：
    权重计算规则:
    1. 截止时间权重 (40%): 距离截止时间越近权重越高
    2. 优先级权重 (35%): High > Medium > Low
    3. 完成率权重 (25%): 完成率越低权重越高
    """
    def calculate_weight(todo):
        now = datetime.now()
        time_score = 0
        
        # 截止时间分数计算
        if todo.deadline:
            time_diff = (todo.deadline - now).total_seconds()
            if time_diff <= 0:
                # 已过期任务
                time_score = 100
            else:
                # 将时间差映射到0-100分，越接近截止时间分数越高
                hours_diff = time_diff / 3600
                if hours_diff > 72:
                    time_score = 10
                else:
                    time_score = 100 - (hours_diff / 72) * 90
        
        # 优先级分数
        priority_scores = {"High": 100, "Medium": 50, "Low": 10}
        priority_score = priority_scores.get(todo.priority, 50)
        
        # 完成率分数（完成率越低分数越高）
        progress_score = 100 - todo.progress
        
        # 综合权重
        total_score = (time_score * 0.4) + (priority_score * 0.35) + (progress_score * 0.25)
        
        # 已完成任务放到最后
        if todo.complete:
            total_score -= 1000
            
        return -total_score  # 负号用于升序排列，分数高的在前
    
    return sorted(todo_list, key=calculate_weight)


@app.route("/add", methods=["POST"])
@login_required
def add():
    title = request.form.get("title")
    priority = request.form.get("priority", "Medium")
    deadline_str = request.form.get("deadline")
    
    deadline = None
    if deadline_str:
        deadline = datetime.fromisoformat(deadline_str)
    
    new_todo = Todo(
        title=title, 
        complete=False,
        owner_id=current_user.id,
        priority=priority,
        deadline=deadline
    )
    db.session.add(new_todo)
    db.session.commit()
    return redirect(url_for("home"))


@app.route("/update/<int:todo_id>")
@login_required
def update(todo_id):
    todo = Todo.query.filter_by(id=todo_id).first()
    
    # 检查权限：任务所有者或被共享用户
    is_owner = todo.owner_id == current_user.id
    is_shared = TodoShare.query.filter_by(todo_id=todo_id, user_id=current_user.id).first() is not None
    
    if not is_owner and not is_shared:
        flash('You do not have permission to update this task')
        return redirect(url_for("home"))
    
    todo.complete = not todo.complete
    db.session.commit()
    return redirect(url_for("home"))


@app.route("/update_progress/<int:todo_id>", methods=["POST"])
@login_required
def update_progress(todo_id):
    todo = Todo.query.filter_by(id=todo_id).first()
    
    # 检查权限：任务所有者或被共享用户
    is_owner = todo.owner_id == current_user.id
    is_shared = TodoShare.query.filter_by(todo_id=todo_id, user_id=current_user.id).first() is not None
    
    if not is_owner and not is_shared:
        flash('You do not have permission to update this task')
        return redirect(url_for("home"))
    
    progress = int(request.form.get("progress", 0))
    todo.progress = max(0, min(100, progress))
    db.session.commit()
    return redirect(url_for("home"))


@app.route("/update_title/<int:todo_id>", methods=["POST"])
@login_required
def update_title(todo_id):
    todo = Todo.query.filter_by(id=todo_id).first()
    
    # 检查权限：任务所有者或被共享用户
    is_owner = todo.owner_id == current_user.id
    is_shared = TodoShare.query.filter_by(todo_id=todo_id, user_id=current_user.id).first() is not None
    
    if not is_owner and not is_shared:
        flash('You do not have permission to update this task')
        return redirect(url_for("home"))
    
    title = request.form.get("title")
    todo.title = title
    db.session.commit()
    return redirect(url_for("home"))


@app.route("/delete/<int:todo_id>")
@login_required
def delete(todo_id):
    todo = Todo.query.filter_by(id=todo_id).first()
    
    # 只有所有者可以删除
    if todo.owner_id != current_user.id:
        flash('You do not have permission to delete this task')
        return redirect(url_for("home"))
    
    # 删除相关的共享记录
    TodoShare.query.filter_by(todo_id=todo_id).delete()
    db.session.delete(todo)
    db.session.commit()
    return redirect(url_for("home"))


@app.route("/share/<int:todo_id>", methods=["POST"])
@login_required
def share(todo_id):
    todo = Todo.query.filter_by(id=todo_id).first()
    
    # 只有所有者可以共享
    if todo.owner_id != current_user.id:
        flash('You do not have permission to share this task')
        return redirect(url_for("home"))
    
    user_id = request.form.get("user_id")
    if user_id:
        existing_share = TodoShare.query.filter_by(todo_id=todo_id, user_id=user_id).first()
        if not existing_share:
            share = TodoShare(todo_id=todo_id, user_id=user_id)
            db.session.add(share)
            db.session.commit()
            flash('Task shared successfully')
    
    return redirect(url_for("home"))


@app.route("/unshare/<int:todo_id>/<int:user_id>")
@login_required
def unshare(todo_id, user_id):
    todo = Todo.query.filter_by(id=todo_id).first()
    
    # 只有所有者可以取消共享
    if todo.owner_id != current_user.id:
        flash('You do not have permission to unshare this task')
        return redirect(url_for("home"))
    
    share = TodoShare.query.filter_by(todo_id=todo_id, user_id=user_id).first()
    if share:
        db.session.delete(share)
        db.session.commit()
        flash('Share revoked successfully')
    
    return redirect(url_for("home"))

if __name__ == "__main__":
    with app.app_context():
        db.create_all()
    app.run(debug=True)
