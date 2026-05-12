# app.py
import os
from datetime import datetime, date, timedelta
from flask import Flask, request, jsonify, session, render_template
from werkzeug.security import generate_password_hash, check_password_hash
from functools import wraps
import sqlite3
import json

app = Flask(__name__)
app.secret_key = os.urandom(24)  # Change this in production

# ==================== DATABASE ====================
DATABASE = 'studyplanner.db'

def get_db():
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn

def init_db():
    with get_db() as conn:
        conn.executescript('''
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                email TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS subjects (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                name TEXT NOT NULL,
                total_units INTEGER DEFAULT 1,
                completed_units INTEGER DEFAULT 0,
                exam_date TEXT,
                weak_areas INTEGER DEFAULT 0,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );
            CREATE TABLE IF NOT EXISTS study_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                subject TEXT NOT NULL,
                duration INTEGER NOT NULL,
                notes TEXT,
                date TEXT NOT NULL,
                time TEXT,
                timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );
        ''')
    print("Database initialized.")

init_db()

# ==================== AUTH DECORATOR ====================
def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if 'user_id' not in session:
            return jsonify({'error': 'Authentication required'}), 401
        return f(*args, **kwargs)
    return decorated

# ==================== AI ENGINE (Helper) ====================
def calculate_difficulty(subject):
    total = max(subject['total_units'], 1)
    completed = subject['completed_units']
    progress = completed / total
    weak_factor = subject['weak_areas'] / total
    exam_date = subject.get('exam_date')
    days_to_exam = 30
    if exam_date:
        try:
            exam = datetime.strptime(exam_date, '%Y-%m-%d').date()
            days_to_exam = max(0, (exam - date.today()).days)
        except:
            pass
    urgency = max(0, 1 - days_to_exam / 60)
    score = (1 - progress) * 40 + weak_factor * 35 + urgency * 25
    score = min(100, max(10, round(score)))
    if score <= 35:
        level, color = 'Easy', 'success'
    elif score <= 65:
        level, color = 'Medium', 'warning'
    else:
        level, color = 'Hard', 'danger'
    return {'score': score, 'level': level, 'color': color}

def generate_study_plan(user_id):
    db = get_db()
    subjects = db.execute('SELECT * FROM subjects WHERE user_id = ?', (user_id,)).fetchall()
    if not subjects:
        return []
    scored = []
    for s in subjects:
        d = dict(s)
        d['ai'] = calculate_difficulty(d)
        scored.append(d)
    scored.sort(key=lambda x: x['ai']['score'], reverse=True)
    
    plan = []
    slots = ['08:00 - 09:30', '10:00 - 11:30', '13:00 - 14:30',
             '15:00 - 16:30', '17:00 - 18:30', '19:00 - 20:30']
    slot_index = 0
    remaining_hours = 6
    
    for subj in scored:
        if slot_index >= len(slots) or remaining_hours <= 0:
            break
        alloc_hours = 2 if subj['ai']['score'] > 60 else 1.5
        alloc_slots = max(1, round(alloc_hours / 1.5))
        for _ in range(alloc_slots):
            if slot_index >= len(slots):
                break
            plan.append({
                'subject': subj['name'],
                'time': slots[slot_index],
                'difficulty': subj['ai']['level'],
                'difficultyColor': subj['ai']['color'],
                'focusArea': 'Focus on weak areas' if subj['weak_areas'] > 0 else 'Review & practice',
                'duration': '90 min'
            })
            slot_index += 1
            remaining_hours -= 1.5
    return plan

def get_streak_data(user_id):
    db = get_db()
    logs = db.execute('SELECT DISTINCT date FROM study_logs WHERE user_id = ? ORDER BY date DESC', (user_id,)).fetchall()
    dates = [row['date'] for row in logs]
    today = date.today().isoformat()
    streak = 0
    for i, d in enumerate(dates):
        expected = (date.today() - timedelta(days=i)).isoformat()
        if d == expected:
            streak += 1
        else:
            break
    last7 = []
    for i in range(6, -1, -1):
        d = date.today() - timedelta(days=i)
        ds = d.isoformat()
        last7.append({
            'date': ds,
            'day': d.strftime('%a'),
            'active': ds in dates,
            'isToday': ds == today
        })
    return {'streak': streak, 'days': last7}

# ==================== AUTH ROUTES ====================
@app.route('/api/register', methods=['POST'])
def register():
    data = request.get_json()
    name = data.get('name')
    email = data.get('email')
    password = data.get('password')
    if not all([name, email, password]):
        return jsonify({'error': 'Missing fields'}), 400
    db = get_db()
    if db.execute('SELECT id FROM users WHERE email = ?', (email,)).fetchone():
        return jsonify({'error': 'Email already registered'}), 400
    password_hash = generate_password_hash(password)
    db.execute('INSERT INTO users (name, email, password_hash) VALUES (?, ?, ?)',
               (name, email, password_hash))
    db.commit()
    user = db.execute('SELECT * FROM users WHERE email = ?', (email,)).fetchone()
    session['user_id'] = user['id']
    session['user_name'] = user['name']
    return jsonify({'message': 'Registered successfully', 'user': {'name': user['name'], 'email': user['email']}})

@app.route('/api/login', methods=['POST'])
def login():
    data = request.get_json()
    email = data.get('email')
    password = data.get('password')
    if not email or not password:
        return jsonify({'error': 'Missing credentials'}), 400
    db = get_db()
    user = db.execute('SELECT * FROM users WHERE email = ?', (email,)).fetchone()
    if not user or not check_password_hash(user['password_hash'], password):
        return jsonify({'error': 'Invalid email or password'}), 401
    session['user_id'] = user['id']
    session['user_name'] = user['name']
    return jsonify({'message': 'Login successful', 'user': {'name': user['name'], 'email': user['email']}})

@app.route('/api/logout', methods=['POST'])
def logout():
    session.clear()
    return jsonify({'message': 'Logged out'})

@app.route('/api/user')
@login_required
def get_user():
    db = get_db()
    user = db.execute('SELECT id, name, email, created_at FROM users WHERE id = ?', (session['user_id'],)).fetchone()
    return jsonify(dict(user))

# ==================== SUBJECT ROUTES ====================
@app.route('/api/subjects', methods=['GET'])
@login_required
def get_subjects():
    db = get_db()
    subjects = db.execute('SELECT * FROM subjects WHERE user_id = ? ORDER BY updated_at DESC', (session['user_id'],)).fetchall()
    return jsonify([dict(s) for s in subjects])

@app.route('/api/subjects', methods=['POST'])
@login_required
def add_subject():
    data = request.get_json()
    required = ['name', 'total_units']
    if not all(k in data for k in required):
        return jsonify({'error': 'Name and total_units required'}), 400
    name = data['name'].strip()
    total_units = int(data['total_units'])
    completed_units = int(data.get('completed_units', 0))
    exam_date = data.get('exam_date', None)
    weak_areas = int(data.get('weak_areas', 0))
    if total_units < 1:
        total_units = 1
    completed_units = min(completed_units, total_units)
    db = get_db()
    db.execute('''INSERT INTO subjects (user_id, name, total_units, completed_units, exam_date, weak_areas)
                  VALUES (?, ?, ?, ?, ?, ?)''',
               (session['user_id'], name, total_units, completed_units, exam_date, weak_areas))
    db.commit()
    return jsonify({'message': 'Subject added'}), 201

@app.route('/api/subjects/<int:subject_id>', methods=['PUT'])
@login_required
def update_subject(subject_id):
    data = request.get_json()
    db = get_db()
    subj = db.execute('SELECT * FROM subjects WHERE id = ? AND user_id = ?', (subject_id, session['user_id'])).fetchone()
    if not subj:
        return jsonify({'error': 'Subject not found'}), 404
    name = data.get('name', subj['name']).strip()
    total_units = int(data.get('total_units', subj['total_units']))
    completed_units = int(data.get('completed_units', subj['completed_units']))
    exam_date = data.get('exam_date', subj['exam_date'])
    weak_areas = int(data.get('weak_areas', subj['weak_areas']))
    if total_units < 1:
        total_units = 1
    completed_units = min(completed_units, total_units)
    db.execute('''UPDATE subjects SET name=?, total_units=?, completed_units=?, exam_date=?, weak_areas=?, updated_at=CURRENT_TIMESTAMP
                  WHERE id=? AND user_id=?''',
               (name, total_units, completed_units, exam_date, weak_areas, subject_id, session['user_id']))
    db.commit()
    return jsonify({'message': 'Subject updated'})

@app.route('/api/subjects/<int:subject_id>', methods=['DELETE'])
@login_required
def delete_subject(subject_id):
    db = get_db()
    db.execute('DELETE FROM subjects WHERE id = ? AND user_id = ?', (subject_id, session['user_id']))
    db.commit()
    return jsonify({'message': 'Subject deleted'})

# ==================== STUDY LOG ROUTES ====================
@app.route('/api/study-logs', methods=['GET'])
@login_required
def get_study_logs():
    db = get_db()
    logs = db.execute('SELECT * FROM study_logs WHERE user_id = ? ORDER BY timestamp DESC', (session['user_id'],)).fetchall()
    return jsonify([dict(l) for l in logs])

@app.route('/api/study-logs', methods=['POST'])
@login_required
def add_study_log():
    data = request.get_json()
    subject = data.get('subject')
    duration = data.get('duration')
    notes = data.get('notes', '')
    if not subject or not duration:
        return jsonify({'error': 'Subject and duration required'}), 400
    now = datetime.now()
    date_str = now.strftime('%Y-%m-%d')
    time_str = now.strftime('%H:%M:%S')
    db = get_db()
    db.execute('''INSERT INTO study_logs (user_id, subject, duration, notes, date, time, timestamp)
                  VALUES (?, ?, ?, ?, ?, ?, ?)''',
               (session['user_id'], subject, duration, notes, date_str, time_str, now.isoformat()))
    # Optionally increment completed units for the subject
    subj = db.execute('SELECT * FROM subjects WHERE user_id = ? AND name = ?', (session['user_id'], subject)).fetchone()
    if subj:
        new_completed = min(subj['total_units'], subj['completed_units'] + max(1, duration // 60))
        db.execute('UPDATE subjects SET completed_units = ? WHERE id = ?', (new_completed, subj['id']))
    db.commit()
    return jsonify({'message': 'Study session logged'}), 201

# ==================== STREAK ====================
@app.route('/api/streak')
@login_required
def get_streak():
    return jsonify(get_streak_data(session['user_id']))

# ==================== AI ENDPOINTS ====================
@app.route('/api/study-plan')
@login_required
def study_plan():
    return jsonify(generate_study_plan(session['user_id']))

@app.route('/api/recommendations')
@login_required
def recommendations():
    db = get_db()
    subjects = db.execute('SELECT * FROM subjects WHERE user_id = ?', (session['user_id'],)).fetchall()
    recs = []
    for s in subjects:
        ai = calculate_difficulty(dict(s))
        total = s['total_units']
        completed = s['completed_units']
        days_left = 30
        if s['exam_date']:
            try:
                exam = datetime.strptime(s['exam_date'], '%Y-%m-%d').date()
                days_left = max(0, (exam - date.today()).days)
            except:
                pass
        if ai['score'] > 60:
            recs.append({'subject': s['name'], 'message': f"⚠️ High priority! Only {total - completed} units left. Exam in {days_left} days.", 'type': 'warning'})
        elif ai['score'] < 35:
            recs.append({'subject': s['name'], 'message': "✅ Doing great! Maintain consistency.", 'type': 'success'})
    if not recs:
        recs.append({'subject': 'General', 'message': 'Add subjects to get AI recommendations.', 'type': 'info'})
    return jsonify(recs[:5])

@app.route('/api/report')
@login_required
def report():
    user_id = session['user_id']
    db = get_db()
    subject_count = db.execute('SELECT COUNT(*) as cnt FROM subjects WHERE user_id = ?', (user_id,)).fetchone()['cnt']
    total_units = db.execute('SELECT COALESCE(SUM(total_units),0) as t FROM subjects WHERE user_id = ?', (user_id,)).fetchone()['t']
    completed_units = db.execute('SELECT COALESCE(SUM(completed_units),0) as c FROM subjects WHERE user_id = ?', (user_id,)).fetchone()['c']
    progress = round((completed_units / total_units * 100) if total_units else 0)
    total_hours = db.execute('SELECT COALESCE(SUM(duration),0) as h FROM study_logs WHERE user_id = ?', (user_id,)).fetchone()['h'] / 60.0
    sessions = db.execute('SELECT COUNT(*) as cnt FROM study_logs WHERE user_id = ?', (user_id,)).fetchone()['cnt']
    streak = get_streak_data(user_id)['streak']
    subjects_breakdown = []
    for s in db.execute('SELECT * FROM subjects WHERE user_id = ?', (user_id,)).fetchall():
        ai = calculate_difficulty(dict(s))
        hours = db.execute('SELECT COALESCE(SUM(duration),0) as h FROM study_logs WHERE user_id=? AND subject=?',
                           (user_id, s['name'])).fetchone()['h'] / 60.0
        subjects_breakdown.append({
            'name': s['name'],
            'progress': round((s['completed_units']/s['total_units'])*100) if s['total_units'] else 0,
            'ai': ai,
            'hours': round(hours, 1)
        })
    return jsonify({
        'subject_count': subject_count,
        'progress': progress,
        'total_hours': round(total_hours, 1),
        'sessions': sessions,
        'streak': streak,
        'subjects_breakdown': subjects_breakdown
    })

# ==================== SERVE FRONTEND ====================
@app.route('/')
def index():
    # If user is logged in, redirect to dashboard; else show login/register.
    # We'll just serve the main single-page app. The frontend determines the view.
    return render_template('index.html')

# ==================== RUN ====================
if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    app.run(host='0.0.0.0', port=port, debug=False)