from flask import Flask, render_template, request, redirect, url_for, flash, session
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import generate_password_hash, check_password_hash
from functools import wraps
import datetime

app = Flask(__name__)
app.secret_key = 'supersecretkey'  # Required for session management

# /// = relative path, //// = absolute path
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///db.sqlite'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
db = SQLAlchemy(app)

# Inject datetime module into Jinja2 template environment
app.jinja_env.globals.update(datetime=datetime)


class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(50), unique=True, nullable=False)
    password_hash = db.Column(db.String(128), nullable=False)
    todos = db.relationship('Todo', backref='owner', lazy=True)
    shared_todos = db.relationship('Todo', secondary='shared_todo', backref=db.backref('shared_with', lazy='dynamic'))

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)


# Association table for todo sharing
shared_todo = db.Table('shared_todo',
    db.Column('todo_id', db.Integer, db.ForeignKey('todo.id'), primary_key=True),
    db.Column('user_id', db.Integer, db.ForeignKey('user.id'), primary_key=True)
)


class Todo(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(100))
    complete = db.Column(db.Boolean, default=False)
    deadline = db.Column(db.DateTime)
    priority = db.Column(db.String(10), default='Medium')
    progress = db.Column(db.Integer, default=0)
    owner_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)


# Decorator to check if user is logged in
def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session:
            flash('Please log in to access this page.', 'error')
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    return decorated_function


@app.route("/")
def home():
    if 'user_id' in session:
        user = User.query.get(session['user_id'])
        # Get all todos for the user (owned and shared)
        owned_todos = Todo.query.filter_by(owner_id=user.id).all()
        shared_todos = user.shared_todos.all()
        todo_list = owned_todos + shared_todos
    else:
        todo_list = []
    return render_template("base.html", todo_list=todo_list, current_user=session.get('user_id'))


@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        if User.query.filter_by(username=username).first():
            flash('Username already exists', 'error')
            return redirect(url_for('register'))
        user = User(username=username)
        user.set_password(password)
        db.session.add(user)
        db.session.commit()
        flash('Registration successful! Please log in.', 'success')
        return redirect(url_for('login'))
    return render_template('register.html')


@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        user = User.query.filter_by(username=username).first()
        if user and user.check_password(password):
            session['user_id'] = user.id
            flash('Logged in successfully!', 'success')
            return redirect(url_for('home'))
        flash('Invalid username or password', 'error')
        return redirect(url_for('login'))
    return render_template('login.html')


@app.route('/logout')
def logout():
    session.pop('user_id', None)
    flash('Logged out successfully!', 'success')
    return redirect(url_for('home'))


@app.route("/add", methods=["POST"])
@login_required
def add():
    title = request.form.get("title")
    deadline_str = request.form.get("deadline")
    priority = request.form.get("priority")
    
    deadline = None
    if deadline_str:
        try:
            deadline = datetime.datetime.strptime(deadline_str, '%Y-%m-%dT%H:%M')
        except ValueError:
            flash('Invalid date format. Please use YYYY-MM-DD HH:MM.', 'error')
            return redirect(url_for('home'))
    
    new_todo = Todo(
        title=title, 
        complete=False, 
        deadline=deadline, 
        priority=priority, 
        owner_id=session['user_id']
    )
    db.session.add(new_todo)
    db.session.commit()
    return redirect(url_for("home"))


@app.route("/update/<int:todo_id>")
@login_required
def update(todo_id):
    todo = Todo.query.filter_by(id=todo_id).first()
    current_user = User.query.get(session['user_id'])
    
    # Check if user is the owner or has been shared this todo
    if todo.owner_id != current_user.id and current_user not in todo.shared_with:
        flash('You do not have permission to update this task.', 'error')
        return redirect(url_for('home'))
    
    todo.complete = not todo.complete
    db.session.commit()
    return redirect(url_for("home"))


@app.route("/delete/<int:todo_id>")
@login_required
def delete(todo_id):
    todo = Todo.query.filter_by(id=todo_id).first()
    current_user = User.query.get(session['user_id'])
    
    # Only owner can delete a todo
    if todo.owner_id != current_user.id:
        flash('You do not have permission to delete this task.', 'error')
        return redirect(url_for('home'))
    
    db.session.delete(todo)
    db.session.commit()
    return redirect(url_for("home"))


@app.route('/share/<int:todo_id>', methods=['POST'])
@login_required
def share_todo(todo_id):
    todo = Todo.query.filter_by(id=todo_id).first()
    current_user = User.query.get(session['user_id'])
    
    # Only owner can share a todo
    if todo.owner_id != current_user.id:
        flash('You do not have permission to share this task.', 'error')
        return redirect(url_for('home'))
    
    username = request.form['username']
    user_to_share = User.query.filter_by(username=username).first()
    if not user_to_share:
        flash('User not found.', 'error')
        return redirect(url_for('home'))
    
    if user_to_share == current_user:
        flash('You cannot share a task with yourself.', 'error')
        return redirect(url_for('home'))
    
    if user_to_share not in todo.shared_with:
        todo.shared_with.append(user_to_share)
        db.session.commit()
        flash(f'Task shared with {username} successfully.', 'success')
    else:
        flash('Task is already shared with this user.', 'info')
    
    return redirect(url_for('home'))


@app.route('/unshare/<int:todo_id>/<int:user_id>')
@login_required
def unshare_todo(todo_id, user_id):
    todo = Todo.query.filter_by(id=todo_id).first()
    current_user = User.query.get(session['user_id'])
    
    # Only owner can unshare a todo
    if todo.owner_id != current_user.id:
        flash('You do not have permission to unshare this task.', 'error')
        return redirect(url_for('home'))
    
    user_to_unshare = User.query.get(user_id)
    if user_to_unshare in todo.shared_with:
        todo.shared_with.remove(user_to_unshare)
        db.session.commit()
        flash(f'Task unshared from {user_to_unshare.username} successfully.', 'success')
    else:
        flash('User does not have access to this task.', 'info')
    
    return redirect(url_for('home'))

if __name__ == "__main__":
    with app.app_context():
        db.create_all()
    app.run(debug=True)
