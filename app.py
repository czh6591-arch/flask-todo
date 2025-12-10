from flask import Flask, render_template, request, redirect, url_for, session, flash
from flask_sqlalchemy import SQLAlchemy
from datetime import datetime, timedelta
from werkzeug.security import generate_password_hash, check_password_hash
import json

app = Flask(__name__)

# /// = relative path, //// = absolute path
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///db.sqlite'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['SECRET_KEY'] = 'your-secret-key-here-change-in-production'
db = SQLAlchemy(app)


class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(50), unique=True, nullable=False)
    password_hash = db.Column(db.String(200), nullable=False)
    todos = db.relationship('Todo', backref='owner', lazy=True)
    
    def set_password(self, password):
        self.password_hash = generate_password_hash(password)
    
    def check_password(self, password):
        return check_password_hash(self.password_hash, password)


class Todo(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(100))
    complete = db.Column(db.Boolean, default=False)
    owner_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    priority = db.Column(db.String(10), default="Medium")  # High, Medium, Low
    deadline = db.Column(db.DateTime)


class TaskShare(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    todo_id = db.Column(db.Integer, db.ForeignKey('todo.id'), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    todo = db.relationship('Todo', backref=db.backref('shares', cascade='all, delete-orphan'))
    user = db.relationship('User', backref='shared_todos')


def login_required(f):
    from functools import wraps
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session:
            flash('Please log in to access this feature.')
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    return decorated_function


def get_current_user():
    if 'user_id' in session:
        return User.query.get(session['user_id'])
    return None


def has_todo_access(todo, user):
    # 检查用户是否是任务所有者或被共享用户
    if not user:
        return False
    if todo.owner_id == user.id:
        return True
    share = TaskShare.query.filter_by(todo_id=todo.id, user_id=user.id).first()
    return share is not None


def can_delete_todo(todo, user):
    # 只有所有者可以删除任务
    if not user:
        return False
    return todo.owner_id == user.id


def can_share_todo(todo, user):
    # 只有所有者可以共享任务
    if not user:
        return False
    return todo.owner_id == user.id


def calculate_task_weight(todo):
    # 计算任务的动态排序权重
    weight = 0
    
    # 优先级权重: High=3, Medium=2, Low=1
    priority_weights = {"High": 3, "Medium": 2, "Low": 1}
    weight += priority_weights.get(todo.priority, 2) * 30
    
    # 截止时间权重
    if todo.deadline:
        time_until_deadline = todo.deadline - datetime.now()
        
        if time_until_deadline < timedelta(hours=24):
            # 24小时内截止，权重最高
            weight += 40
        elif time_until_deadline < timedelta(days=3):
            # 3天内截止
            weight += 25
        elif time_until_deadline < timedelta(days=7):
            # 一周内截止
            weight += 10
    
    # 完成状态权重: 未完成的任务权重更高
    if not todo.complete:
        weight += 20
    
    # 反向权重：已完成的任务权重降低
    if todo.complete:
        weight -= 50
    
    return weight


@app.route("/")
def home():
    user = get_current_user()
    todo_list = []
    
    if user:
        # 获取用户自己的任务和共享给用户的任务
        own_todos = Todo.query.filter_by(owner_id=user.id).all()
        shared_todos = Todo.query.join(TaskShare).filter(TaskShare.user_id == user.id).all()
        todo_list = own_todos + shared_todos
        
        # 按动态权重排序
        todo_list.sort(key=lambda x: calculate_task_weight(x), reverse=True)
    
    return render_template("base.html", todo_list=todo_list, current_user=user)


@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        username = request.form.get('username')
        password = request.form.get('password')
        
        if User.query.filter_by(username=username).first():
            flash('Username already exists')
            return redirect(url_for('register'))
            
        user = User(username=username)
        user.set_password(password)
        db.session.add(user)
        db.session.commit()
        
        session['user_id'] = user.id
        flash('Registration successful!')
        return redirect(url_for('home'))
    
    return render_template('register.html')


@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form.get('username')
        password = request.form.get('password')
        
        user = User.query.filter_by(username=username).first()
        if user and user.check_password(password):
            session['user_id'] = user.id
            flash('Logged in successfully!')
            return redirect(url_for('home'))
        
        flash('Invalid username or password')
        return redirect(url_for('login'))
    
    return render_template('login.html')


@app.route('/logout')
def logout():
    session.pop('user_id', None)
    flash('Logged out successfully!')
    return redirect(url_for('home'))


@app.route("/add", methods=["POST"])
@login_required
def add():
    title = request.form.get("title")
    priority = request.form.get("priority", "Medium")
    deadline_str = request.form.get("deadline")
    
    deadline = None
    if deadline_str:
        deadline = datetime.strptime(deadline_str, '%Y-%m-%dT%H:%M')
    
    user = get_current_user()
    new_todo = Todo(title=title, complete=False, owner_id=user.id, priority=priority, deadline=deadline)
    db.session.add(new_todo)
    db.session.commit()
    return redirect(url_for("home"))


@app.route("/update/<int:todo_id>")
@login_required
def update(todo_id):
    todo = Todo.query.filter_by(id=todo_id).first()
    user = get_current_user()
    
    if not has_todo_access(todo, user):
        flash('You do not have permission to update this task')
        return redirect(url_for("home"))
    
    todo.complete = not todo.complete
    db.session.commit()
    return redirect(url_for("home"))


@app.route("/delete/<int:todo_id>")
@login_required
def delete(todo_id):
    todo = Todo.query.filter_by(id=todo_id).first()
    user = get_current_user()
    
    if not can_delete_todo(todo, user):
        flash('You do not have permission to delete this task')
        return redirect(url_for("home"))
    
    db.session.delete(todo)
    db.session.commit()
    return redirect(url_for("home"))


@app.route("/share/<int:todo_id>", methods=['POST'])
@login_required
def share_todo(todo_id):
    todo = Todo.query.filter_by(id=todo_id).first()
    user = get_current_user()
    
    if not can_share_todo(todo, user):
        flash('You do not have permission to share this task')
        return redirect(url_for("home"))
    
    username = request.form.get('username')
    share_user = User.query.filter_by(username=username).first()
    
    if not share_user:
        flash('User not found')
        return redirect(url_for("home"))
    
    if share_user.id == user.id:
        flash('You cannot share the task with yourself')
        return redirect(url_for("home"))
    
    existing_share = TaskShare.query.filter_by(todo_id=todo_id, user_id=share_user.id).first()
    if existing_share:
        flash('Task is already shared with this user')
        return redirect(url_for("home"))
    
    share = TaskShare(todo_id=todo_id, user_id=share_user.id)
    db.session.add(share)
    db.session.commit()
    flash(f'Task shared with {username} successfully!')
    return redirect(url_for("home"))


@app.route("/unshare/<int:todo_id>/<int:user_id>")
@login_required
def unshare_todo(todo_id, user_id):
    todo = Todo.query.filter_by(id=todo_id).first()
    user = get_current_user()
    
    if not can_share_todo(todo, user):
        flash('You do not have permission to unshare this task')
        return redirect(url_for("home"))
    
    share = TaskShare.query.filter_by(todo_id=todo_id, user_id=user_id).first()
    if share:
        db.session.delete(share)
        db.session.commit()
        flash('Access revoked successfully!')
    
    return redirect(url_for("home"))

if __name__ == "__main__":
    with app.app_context():
        db.create_all()
    app.run(debug=True)
