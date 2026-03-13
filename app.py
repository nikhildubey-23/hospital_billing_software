import os
import random
import string
from datetime import datetime, date, timedelta
from functools import wraps

from flask import Flask, render_template, redirect, url_for, request, flash, jsonify, send_file, abort
from werkzeug.utils import secure_filename

from config import config
from extensions import db, login_manager, csrf
from models import User, Patient, Doctor, Appointment, Token, LabTest, LabReport, Medicine, Supplier, Purchase, PurchaseItem, Bill, BillItem, Payment, Prescription, PrescriptionItem, Expense, AuditLog


def create_app(config_name='default'):
    app = Flask(__name__)
    app.config.from_object(config[config_name])
    
    db.init_app(app)
    login_manager.init_app(app)
    csrf.init_app(app)
    
    @login_manager.user_loader
    def load_user(user_id):
        return User.query.get(int(user_id))
    
    register_routes(app)
    register_filters(app)
    
    return app


def register_filters(app):
    @app.template_filter('datetime')
    def format_datetime(value, format='%d-%m-%Y %H:%M'):
        if value:
            return value.strftime(format)
        return ''
    
    @app.template_filter('date')
    def format_date(value, format='%d-%m-%Y'):
        if value:
            return value.strftime(format)
        return ''
    
    @app.template_filter('currency')
    def format_currency(value):
        if value:
            return f"₹{value:,.2f}"
        return '₹0.00'


def register_routes(app):
    
    @app.route('/')
    def index():
        if current_user.is_authenticated:
            return redirect(url_for('dashboard'))
        return redirect(url_for('login'))
    
    @app.route('/login', methods=['GET', 'POST'])
    def login():
        if current_user.is_authenticated:
            return redirect(url_for('dashboard'))
        
        if request.method == 'POST':
            username = request.form.get('username')
            password = request.form.get('password')
            
            user = User.query.filter_by(username=username).first()
            
            if user and user.check_password(password) and user.is_active:
                login_user(user)
                log_audit(user.id, 'login', 'users', user.id, f'User {user.username} logged in')
                
                next_page = request.args.get('next')
                return redirect(next_page or url_for('dashboard'))
            else:
                flash('Invalid username or password', 'error')
        
        return render_template('login.html')
    
    @app.route('/logout')
    @login_required
    def logout():
        log_audit(current_user.id, 'logout', 'users', current_user.id, f'User {current_user.username} logged out')
        logout_user()
        return redirect(url_for('login'))
    
    @app.route('/dashboard')
    @login_required
    def dashboard():
        today = date.today()
        
        today_patients = Patient.query.filter(db.func.date(Patient.created_at) == today).count()
        
        today_bills = Bill.query.filter(db.func.date(Bill.created_at) == today, Bill.status == 'paid').all()
        today_revenue = sum(b.net_amount for b in today_bills)
        
        lab_tests_today = LabReport.query.filter(db.func.date(LabReport.created_at) == today).count()
        
        pharmacy_bills = Bill.query.filter(
            db.func.date(Bill.created_at) == today,
            Bill.bill_type == 'PHARMACY',
            Bill.status == 'paid'
        ).all()
        pharmacy_sales = sum(b.net_amount for b in pharmacy_bills)
        
        recent_activities = AuditLog.query.order_by(AuditLog.timestamp.desc()).limit(10).all()
        
        return render_template('dashboard.html',
            today_patients=today_patients,
            today_revenue=today_revenue,
            lab_tests_today=lab_tests_today,
            pharmacy_sales=pharmacy_sales,
            recent_activities=recent_activities)
    
    @app.route('/patients')
    @login_required
    def patients():
        search = request.args.get('search', '')
        page = request.args.get('page', 1, type=int)
        
        query = Patient.query
        if search:
            query = query.filter(
                (Patient.patient_id.ilike(f'%{search}%')) |
                (Patient.first_name.ilike(f'%{search}%')) |
                (Patient.last_name.ilike(f'%{search}%')) |
                (Patient.phone.ilike(f'%{search}%'))
            )
        
        patients_list = query.order_by(Patient.created_at.desc()).paginate(page=page, per_page=20)
        
        return render_template('patients/list.html', patients=patients_list, search=search)
    
    @app.route('/patients/add', methods=['GET', 'POST'])
    @login_required
    def patients_add():
        if request.method == 'POST':
            last_patient = Patient.query.order_by(Patient.id.desc()).first()
            new_id = (last_patient.id + 1) if last_patient else 1
            patient_id = f"PN{new_id:05d}"
            
            patient = Patient(
                patient_id=patient_id,
                first_name=request.form.get('first_name'),
                last_name=request.form.get('last_name'),
                gender=request.form.get('gender'),
                dob=datetime.strptime(request.form.get('dob'), '%Y-%m-%d').date() if request.form.get('dob') else None,
                phone=request.form.get('phone'),
                email=request.form.get('email'),
                address=request.form.get('address'),
                blood_group=request.form.get('blood_group'),
                emergency_contact=request.form.get('emergency_contact'),
                emergency_name=request.form.get('emergency_name')
            )
            
            db.session.add(patient)
            db.session.commit()
            
            log_audit(current_user.id, 'create', 'patients', patient.id, f'Created patient {patient.patient_id}')
            flash('Patient added successfully', 'success')
            return redirect(url_for('patients'))
        
        return render_template('patients/add.html')
    
    @app.route('/patients/<int:id>')
    @login_required
    def patients_view(id):
        patient = Patient.query.get_or_404(id)
        appointments = Appointment.query.filter_by(patient_id=id).order_by(Appointment.created_at.desc()).limit(10).all()
        bills = Bill.query.filter_by(patient_id=id).order_by(Bill.created_at.desc()).limit(10).all()
        prescriptions = Prescription.query.filter_by(patient_id=id).order_by(Prescription.created_at.desc()).limit(10).all()
        
        return render_template('patients/view.html', patient=patient, appointments=appointments, bills=bills, prescriptions=prescriptions)
    
    @app.route('/patients/<int:id>/edit', methods=['GET', 'POST'])
    @login_required
    def patients_edit(id):
        patient = Patient.query.get_or_404(id)
        
        if request.method == 'POST':
            patient.first_name = request.form.get('first_name')
            patient.last_name = request.form.get('last_name')
            patient.gender = request.form.get('gender')
            patient.dob = datetime.strptime(request.form.get('dob'), '%Y-%m-%d').date() if request.form.get('dob') else None
            patient.phone = request.form.get('phone')
            patient.email = request.form.get('email')
            patient.address = request.form.get('address')
            patient.blood_group = request.form.get('blood_group')
            patient.emergency_contact = request.form.get('emergency_contact')
            patient.emergency_name = request.form.get('emergency_name')
            
            db.session.commit()
            log_audit(current_user.id, 'update', 'patients', patient.id, f'Updated patient {patient.patient_id}')
            flash('Patient updated successfully', 'success')
            return redirect(url_for('patients_view', id=patient.id))
        
        return render_template('patients/edit.html', patient=patient)
    
    @app.route('/patients/<int:id>/documents', methods=['GET', 'POST'])
    @login_required
    def patients_documents(id):
        patient = Patient.query.get_or_404(id)
        
        if request.method == 'POST':
            if 'document' not in request.files:
                flash('No file selected', 'error')
                return redirect(url_for('patients_documents', id=id))
            
            file = request.files['document']
            if file.filename == '':
                flash('No file selected', 'error')
                return redirect(url_for('patients_documents', id=id))
            
            if file:
                filename = secure_filename(f"{patient.patient_id}_{datetime.now().strftime('%Y%m%d%H%M%S')}_{file.filename}")
                file.save(os.path.join(app.config['UPLOAD_FOLDER'], 'documents', filename))
                flash('Document uploaded successfully', 'success')
        
        return render_template('patients/documents.html', patient=patient)
    
    @app.route('/doctors')
    @login_required
    def doctors():
        department = request.args.get('department')
        query = Doctor.query
        if department:
            query = query.filter_by(department=department)
        
        doctors_list = query.filter_by(is_active=True).all()
        departments = db.session.query(Doctor.department).distinct().all()
        
        return render_template('doctors/list.html', doctors=doctors_list, departments=[d[0] for d in departments], selected_dept=department)
    
    @app.route('/doctors/add', methods=['GET', 'POST'])
    @login_required
    def doctors_add():
        if not current_user.role in ['admin']:
            flash('Access denied', 'error')
            return redirect(url_for('doctors'))
        
        if request.method == 'POST':
            last_doctor = Doctor.query.order_by(Doctor.id.desc()).first()
            new_id = (last_doctor.id + 1) if last_doctor else 1
            doctor_id = f"DR{new_id:03d}"
            
            doctor = Doctor(
                doctor_id=doctor_id,
                first_name=request.form.get('first_name'),
                last_name=request.form.get('last_name'),
                department=request.form.get('department'),
                specialization=request.form.get('specialization'),
                consultation_fee=float(request.form.get('consultation_fee') or 0),
                phone=request.form.get('phone'),
                email=request.form.get('email'),
                schedule=request.form.get('schedule')
            )
            
            db.session.add(doctor)
            db.session.commit()
            
            log_audit(current_user.id, 'create', 'doctors', doctor.id, f'Created doctor {doctor.doctor_id}')
            flash('Doctor added successfully', 'success')
            return redirect(url_for('doctors'))
        
        return render_template('doctors/add.html')
    
    @app.route('/doctors/<int:id>/edit', methods=['GET', 'POST'])
    @login_required
    def doctors_edit(id):
        if not current_user.role in ['admin']:
            flash('Access denied', 'error')
            return redirect(url_for('doctors'))
        
        doctor = Doctor.query.get_or_404(id)
        
        if request.method == 'POST':
            doctor.first_name = request.form.get('first_name')
            doctor.last_name = request.form.get('last_name')
            doctor.department = request.form.get('department')
            doctor.specialization = request.form.get('specialization')
            doctor.consultation_fee = float(request.form.get('consultation_fee') or 0)
            doctor.phone = request.form.get('phone')
            doctor.email = request.form.get('email')
            doctor.schedule = request.form.get('schedule')
            
            db.session.commit()
            log_audit(current_user.id, 'update', 'doctors', doctor.id, f'Updated doctor {doctor.doctor_id}')
            flash('Doctor updated successfully', 'success')
            return redirect(url_for('doctors'))
        
        return render_template('doctors/edit.html', doctor=doctor)
    
    @app.route('/appointments')
    @login_required
    def appointments():
        date_filter = request.args.get('date', date.today())
        if isinstance(date_filter, str):
            date_filter = datetime.strptime(date_filter, '%Y-%m-%d').date()
        
        doctor_id = request.args.get('doctor_id', type=int)
        
        query = Appointment.query.filter_by(appointment_date=date_filter)
        if doctor_id:
            query = query.filter_by(doctor_id=doctor_id)
        
        appointments_list = query.order_by(Appointment.token_number).all()
        doctors = Doctor.query.filter_by(is_active=True).all()
        
        return render_template('reception/appointments.html', 
            appointments=appointments_list, 
            doctors=doctors,
            selected_date=date_filter,
            selected_doctor=doctor_id)
    
    @app.route('/appointments/add', methods=['GET', 'POST'])
    @login_required
    def appointments_add():
        if request.method == 'POST':
            patient_id = request.form.get('patient_id', type=int)
            doctor_id = request.form.get('doctor_id', type=int)
            appointment_date = datetime.strptime(request.form.get('appointment_date'), '%Y-%m-%d').date()
            appointment_time = datetime.strptime(request.form.get('appointment_time'), '%H:%M').time() if request.form.get('appointment_time') else None
            
            last_token = Appointment.query.filter_by(
                doctor_id=doctor_id,
                appointment_date=appointment_date
            ).order_by(Appointment.token_number.desc()).first()
            
            token_number = (last_token.token_number + 1) if last_token else 1
            
            appointment = Appointment(
                patient_id=patient_id,
                doctor_id=doctor_id,
                appointment_date=appointment_date,
                appointment_time=appointment_time,
                token_number=token_number,
                notes=request.form.get('notes'),
                created_by=current_user.id
            )
            
            db.session.add(appointment)
            db.session.commit()
            
            log_audit(current_user.id, 'create', 'appointments', appointment.id, 
                f'Created appointment for patient {patient_id} with doctor {doctor_id}')
            
            flash(f'Appointment booked. Token number: {token_number}', 'success')
            return redirect(url_for('appointments'))
        
        patient_id = request.args.get('patient_id', type=int)
        patients = Patient.query.order_by(Patient.first_name).all()
        doctors = Doctor.query.filter_by(is_active=True).all()
        
        return render_template('reception/appointments_add.html', 
            patients=patients, 
            doctors=doctors,
            selected_patient=patient_id)
    
    @app.route('/queue')
    @login_required
    def queue():
        doctor_id = request.args.get('doctor_id', type=int)
        today = date.today()
        
        query = Token.query.filter_by(date=today)
        if doctor_id:
            query = query.filter_by(doctor_id=doctor_id)
        
        tokens = query.order_by(Token.token_number).all()
        doctors = Doctor.query.filter_by(is_active=True).all()
        
        return render_template('reception/queue.html', tokens=tokens, doctors=doctors, selected_doctor=doctor_id)
    
    @app.route('/queue/add', methods=['GET', 'POST'])
    @login_required
    def queue_add():
        if request.method == 'POST':
            patient_id = request.form.get('patient_id', type=int)
            doctor_id = request.form.get('doctor_id', type=int)
            
            today = date.today()
            last_token = Token.query.filter_by(doctor_id=doctor_id, date=today).order_by(Token.token_number.desc()).first()
            token_number = (last_token.token_number + 1) if last_token else 1
            
            token = Token(
                patient_id=patient_id,
                doctor_id=doctor_id,
                token_number=token_number,
                date=today
            )
            
            db.session.add(token)
            db.session.commit()
            
            flash(f'Token generated: {token_number}', 'success')
            return redirect(url_for('queue', doctor_id=doctor_id))
        
        patient_id = request.args.get('patient_id', type=int)
        doctor_id = request.args.get('doctor_id', type=int)
        patients = Patient.query.order_by(Patient.first_name).all()
        doctors = Doctor.query.filter_by(is_active=True).all()
        
        return render_template('reception/queue_add.html', 
            patients=patients, 
            doctors=doctors,
            selected_patient=patient_id,
            selected_doctor=doctor_id)
    
    @app.route('/queue/<int:id>/call')
    @login_required
    def queue_call(id):
        token = Token.query.get_or_404(id)
        token.status = 'called'
        token.called_at = datetime.utcnow()
        db.session.commit()
        
        flash(f'Calling token {token.token_number}', 'success')
        return redirect(url_for('queue', doctor_id=token.doctor_id))
    
    @app.route('/queue/<int:id>/complete')
    @login_required
    def queue_complete(id):
        token = Token.query.get_or_404(id)
        token.status = 'completed'
        db.session.commit()
        
        flash('Token marked as completed', 'success')
        return redirect(url_for('queue', doctor_id=token.doctor_id))
    
    @app.route('/billing')
    @login_required
    def billing():
        patient_id = request.args.get('patient_id', type=int)
        bill_type = request.args.get('bill_type', 'OPD')
        
        patients = Patient.query.order_by(Patient.first_name).all()
        doctors = Doctor.query.filter_by(is_active=True).all()
        
        selected_patient = Patient.query.get(patient_id) if patient_id else None
        
        return render_template('billing/index.html',
            patients=patients,
            doctors=doctors,
            selected_patient=selected_patient,
            bill_type=bill_type)
    
    @app.route('/billing/create', methods=['POST'])
    @login_required
    def billing_create():
        patient_id = request.form.get('patient_id', type=int)
        bill_type = request.form.get('bill_type')
        
        last_bill = Bill.query.order_by(Bill.id.desc()).first()
        new_id = (last_bill.id + 1) if last_bill else 1
        bill_number = f"BN{date.today().strftime('%Y%m%d')}{new_id:04d}"
        
        items_data = request.form.getlist('item_name[]')
        quantities = request.form.getlist('quantity[]')
        rates = request.form.getlist('rate[]')
        
        total_amount = 0
        bill = Bill(
            bill_number=bill_number,
            patient_id=patient_id,
            bill_type=bill_type,
            total_amount=0,
            net_amount=0,
            created_by=current_user.id
        )
        db.session.add(bill)
        db.session.flush()
        
        for i, item_name in enumerate(items_data):
            if item_name:
                quantity = int(quantities[i]) if i < len(quantities) else 1
                rate = float(rates[i]) if i < len(rates) else 0
                amount = quantity * rate
                total_amount += amount
                
                item = BillItem(
                    bill_id=bill.id,
                    item_name=item_name,
                    quantity=quantity,
                    rate=rate,
                    amount=amount
                )
                db.session.add(item)
        
        discount_percent = float(request.form.get('discount_percent') or 0)
        discount = total_amount * discount_percent / 100
        net_amount = total_amount - discount
        
        bill.total_amount = total_amount
        bill.discount = discount
        bill.discount_percent = discount_percent
        bill.net_amount = net_amount
        bill.payment_mode = request.form.get('payment_mode')
        
        if net_amount == 0:
            bill.status = 'paid'
        
        db.session.commit()
        
        log_audit(current_user.id, 'create', 'bills', bill.id, f'Created bill {bill.bill_number}')
        
        flash(f'Bill created: {bill.bill_number}', 'success')
        return redirect(url_for('billing_view', id=bill.id))
    
    @app.route('/billing/<int:id>')
    @login_required
    def billing_view(id):
        bill = Bill.query.get_or_404(id)
        return render_template('billing/view.html', bill=bill)
    
    @app.route('/billing/<int:id>/pay', methods=['POST'])
    @login_required
    def billing_pay(id):
        bill = Bill.query.get_or_404(id)
        
        amount = float(request.form.get('amount'))
        payment_mode = request.form.get('payment_mode')
        transaction_id = request.form.get('transaction_id', '')
        
        payment = Payment(
            bill_id=bill.id,
            amount=amount,
            payment_mode=payment_mode,
            transaction_id=transaction_id
        )
        db.session.add(payment)
        
        total_paid = sum(p.amount for p in bill.payments) + amount
        if total_paid >= bill.net_amount:
            bill.status = 'paid'
        
        db.session.commit()
        
        log_audit(current_user.id, 'payment', 'bills', bill.id, f'Payment of {amount} received')
        
        flash('Payment recorded successfully', 'success')
        return redirect(url_for('billing_view', id=bill.id))
    
    @app.route('/billing/<int:id>/print')
    @login_required
    def billing_print(id):
        bill = Bill.query.get_or_404(id)
        return render_template('billing/print.html', bill=bill)
    
    @app.route('/billing/<int:id>/pdf')
    @login_required
    def billing_pdf(id):
        bill = Bill.query.get_or_404(id)
        
        try:
            from reportlab.lib.pagesizes import letter
            from reportlab.lib import colors
            from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
            from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
            from reportlab.lib.units import inch
            
            pdf_path = os.path.join(app.config['UPLOAD_FOLDER'], 'bills', f'{bill.bill_number}.pdf')
            os.makedirs(os.path.dirname(pdf_path), exist_ok=True)
            
            doc = SimpleDocTemplate(pdf_path, pagesize=letter)
            elements = []
            styles = getSampleStyleSheet()
            
            elements.append(Paragraph("<b>SNB Hospital</b>", styles['Title']))
            elements.append(Paragraph("Hospital Management & Billing System", styles['Normal']))
            elements.append(Spacer(1, 20))
            
            patient_info = [
                ['Bill Number:', bill.bill_number],
                ['Patient:', bill.patient.full_name],
                ['Date:', bill.created_at.strftime('%d-%m-%Y %H:%M')],
                ['Bill Type:', bill.bill_type]
            ]
            t = Table(patient_info, colWidths=[2*inch, 4*inch])
            t.setStyle(TableStyle([
                ('FONTNAME', (0, 0), (0, -1), 'Helvetica-Bold'),
                ('FONTNAME', (1, 0), (1, -1), 'Helvetica'),
            ]))
            elements.append(t)
            elements.append(Spacer(1, 20))
            
            items_data = [['Item', 'Qty', 'Rate', 'Amount']]
            for item in bill.items:
                items_data.append([item.item_name, str(item.quantity), f"₹{item.rate:.2f}", f"₹{item.amount:.2f}"])
            
            items_data.append(['', '', 'Total:', f"₹{bill.total_amount:.2f}"])
            if bill.discount > 0:
                items_data.append(['', '', 'Discount:', f"₹{bill.discount:.2f}"])
            items_data.append(['', '', 'Net Amount:', f"₹{bill.net_amount:.2f}"])
            
            items_table = Table(items_data, colWidths=[3*inch, 1*inch, 1.5*inch, 1.5*inch])
            items_table.setStyle(TableStyle([
                ('BACKGROUND', (0, 0), (-1, 0), colors.grey),
                ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
                ('ALIGN', (0, 0), (-1, -1), 'LEFT'),
                ('ALIGN', (1, 0), (-1, -1), 'RIGHT'),
                ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
                ('FONTSIZE', (0, 0), (-1, 0), 10),
                ('BOTTOMPADDING', (0, 0), (-1, 0), 12),
                ('GRID', (0, 0), (-1, -1), 1, colors.black),
            ]))
            elements.append(items_table)
            
            doc.build(elements)
            
            return send_file(pdf_path, as_attachment=True)
            
        except Exception as e:
            flash(f'Error generating PDF: {str(e)}', 'error')
            return redirect(url_for('billing_view', id=bill.id))
    
    @app.route('/billing/list')
    @login_required
    def billing_list():
        date_from = request.args.get('date_from')
        date_to = request.args.get('date_to')
        bill_type = request.args.get('bill_type')
        status = request.args.get('status')
        page = request.args.get('page', 1, type=int)
        
        query = Bill.query
        if date_from:
            query = query.filter(Bill.created_at >= datetime.strptime(date_from, '%Y-%m-%d'))
        if date_to:
            query = query.filter(Bill.created_at <= datetime.strptime(date_to, '%Y-%m-%d') + timedelta(days=1))
        if bill_type:
            query = query.filter_by(bill_type=bill_type)
        if status:
            query = query.filter_by(status=status)
        
        bills = query.order_by(Bill.created_at.desc()).paginate(page=page, per_page=20)
        
        return render_template('billing/list.html', bills=bills)
    
    @app.route('/lab/tests')
    @login_required
    def lab_tests():
        tests = LabTest.query.filter_by(is_active=True).all()
        return render_template('lab/tests.html', tests=tests)
    
    @app.route('/lab/tests/add', methods=['GET', 'POST'])
    @login_required
    def lab_tests_add():
        if request.method == 'POST':
            test = LabTest(
                test_name=request.form.get('test_name'),
                test_code=request.form.get('test_code'),
                category=request.form.get('category'),
                price=float(request.form.get('price') or 0),
                description=request.form.get('description')
            )
            db.session.add(test)
            db.session.commit()
            
            flash('Lab test added successfully', 'success')
            return redirect(url_for('lab_tests'))
        
        return render_template('lab/tests_add.html')
    
    @app.route('/lab/reports')
    @login_required
    def lab_reports():
        patient_id = request.args.get('patient_id', type=int)
        status = request.args.get('status')
        
        query = LabReport.query
        if patient_id:
            query = query.filter_by(patient_id=patient_id)
        if status:
            query = query.filter_by(status=status)
        
        reports = query.order_by(LabReport.created_at.desc()).all()
        patients = Patient.query.order_by(Patient.first_name).all()
        
        return render_template('lab/reports.html', reports=reports, patients=patients)
    
    @app.route('/lab/reports/add', methods=['GET', 'POST'])
    @login_required
    def lab_reports_add():
        if request.method == 'POST':
            patient_id = request.form.get('patient_id', type=int)
            test_id = request.form.get('test_id', type=int)
            
            report = LabReport(
                patient_id=patient_id,
                test_id=test_id,
                status='pending'
            )
            db.session.add(report)
            db.session.commit()
            
            flash('Lab report entry created', 'success')
            return redirect(url_for('lab_reports'))
        
        patients = Patient.query.order_by(Patient.first_name).all()
        tests = LabTest.query.filter_by(is_active=True).all()
        
        return render_template('lab/reports_add.html', patients=patients, tests=tests)
    
    @app.route('/lab/reports/<int:id>/result', methods=['GET', 'POST'])
    @login_required
    def lab_reports_result(id):
        report = LabReport.query.get_or_404(id)
        
        if request.method == 'POST':
            report.result = request.form.get('result')
            report.normal_range = request.form.get('normal_range')
            report.unit = request.form.get('unit')
            report.status = 'completed'
            
            db.session.commit()
            flash('Report result saved', 'success')
            return redirect(url_for('lab_reports'))
        
        return render_template('lab/reports_result.html', report=report)
    
    @app.route('/lab/reports/<int:id>/upload', methods=['GET', 'POST'])
    @login_required
    def lab_reports_upload(id):
        report = LabReport.query.get_or_404(id)
        
        if request.method == 'POST':
            if 'report_file' not in request.files:
                flash('No file selected', 'error')
                return redirect(url_for('lab_reports_upload', id=id))
            
            file = request.files['report_file']
            if file.filename == '':
                flash('No file selected', 'error')
                return redirect(url_for('lab_reports_upload', id=id))
            
            if file:
                filename = secure_filename(f"LR{report.id}_{datetime.now().strftime('%Y%m%d%H%M%S')}_{file.filename}")
                file.save(os.path.join(app.config['UPLOAD_FOLDER'], 'reports', filename))
                
                report.report_file = filename
                db.session.commit()
                
                flash('Report uploaded successfully', 'success')
        
        return render_template('lab/reports_upload.html', report=report)
    
    @app.route('/lab/reports/<int:id>/download')
    @login_required
    def lab_reports_download(id):
        report = LabReport.query.get_or_404(id)
        
        if not report.report_file:
            flash('No file attached', 'error')
            return redirect(url_for('lab_reports'))
        
        file_path = os.path.join(app.config['UPLOAD_FOLDER'], 'reports', report.report_file)
        return send_file(file_path, as_attachment=True)
    
    @app.route('/pharmacy')
    @login_required
    def pharmacy():
        search = request.args.get('search', '')
        
        query = Medicine.query
        if search:
            query = query.filter(
                (Medicine.medicine_name.ilike(f'%{search}%')) |
                (Medicine.generic_name.ilike(f'%{search}%'))
            )
        
        medicines = query.order_by(Medicine.medicine_name).all()
        
        return render_template('pharmacy/index.html', medicines=medicines, search=search)
    
    @app.route('/pharmacy/billing', methods=['GET', 'POST'])
    @login_required
    def pharmacy_billing():
        if request.method == 'POST':
            patient_id = request.form.get('patient_id', type=int)
            
            last_bill = Bill.query.order_by(Bill.id.desc()).first()
            new_id = (last_bill.id + 1) if last_bill else 1
            bill_number = f"PN{date.today().strftime('%Y%m%d')}{new_id:04d}"
            
            medicine_ids = request.form.getlist('medicine_id[]')
            quantities = request.form.getlist('quantity[]')
            
            total_amount = 0
            bill = Bill(
                bill_number=bill_number,
                patient_id=patient_id,
                bill_type='PHARMACY',
                total_amount=0,
                net_amount=0,
                created_by=current_user.id
            )
            db.session.add(bill)
            db.session.flush()
            
            for i, medicine_id in enumerate(medicine_ids):
                if medicine_id:
                    quantity = int(quantities[i]) if i < len(quantities) else 1
                    medicine = Medicine.query.get(medicine_id)
                    
                    if medicine and medicine.quantity >= quantity:
                        rate = medicine.price
                        amount = quantity * rate
                        total_amount += amount
                        
                        item = BillItem(
                            bill_id=bill.id,
                            item_name=medicine.medicine_name,
                            item_type='MEDICINE',
                            item_id=medicine.id,
                            quantity=quantity,
                            rate=rate,
                            amount=amount
                        )
                        db.session.add(item)
                        
                        medicine.quantity -= quantity
            
            discount_percent = float(request.form.get('discount_percent') or 0)
            discount = total_amount * discount_percent / 100
            net_amount = total_amount - discount
            
            bill.total_amount = total_amount
            bill.discount = discount
            bill.discount_percent = discount_percent
            bill.net_amount = net_amount
            bill.payment_mode = request.form.get('payment_mode')
            
            if net_amount == 0:
                bill.status = 'paid'
            
            db.session.commit()
            
            flash(f'Pharmacy bill created: {bill.bill_number}', 'success')
            return redirect(url_for('billing_view', id=bill.id))
        
        patient_id = request.args.get('patient_id', type=int)
        patients = Patient.query.order_by(Patient.first_name).all()
        medicines = Medicine.query.filter(Medicine.quantity > 0).order_by(Medicine.medicine_name).all()
        
        return render_template('pharmacy/billing.html', patients=patients, medicines=medicines)
    
    @app.route('/pharmacy/medicines/add', methods=['GET', 'POST'])
    @login_required
    def pharmacy_medicines_add():
        if request.method == 'POST':
            medicine = Medicine(
                medicine_name=request.form.get('medicine_name'),
                generic_name=request.form.get('generic_name'),
                manufacturer=request.form.get('manufacturer'),
                category=request.form.get('category'),
                unit=request.form.get('unit'),
                price=float(request.form.get('price') or 0),
                batch_number=request.form.get('batch_number'),
                expiry_date=datetime.strptime(request.form.get('expiry_date'), '%Y-%m-%d').date() if request.form.get('expiry_date') else None,
                quantity=int(request.form.get('quantity') or 0),
                reorder_level=int(request.form.get('reorder_level') or 10)
            )
            db.session.add(medicine)
            db.session.commit()
            
            flash('Medicine added successfully', 'success')
            return redirect(url_for('pharmacy'))
        
        return render_template('pharmacy/medicines_add.html')
    
    @app.route('/pharmacy/medicines/<int:id>/edit', methods=['GET', 'POST'])
    @login_required
    def pharmacy_medicines_edit(id):
        medicine = Medicine.query.get_or_404(id)
        
        if request.method == 'POST':
            medicine.medicine_name = request.form.get('medicine_name')
            medicine.generic_name = request.form.get('generic_name')
            medicine.manufacturer = request.form.get('manufacturer')
            medicine.category = request.form.get('category')
            medicine.unit = request.form.get('unit')
            medicine.price = float(request.form.get('price') or 0)
            medicine.batch_number = request.form.get('batch_number')
            medicine.expiry_date = datetime.strptime(request.form.get('expiry_date'), '%Y-%m-%d').date() if request.form.get('expiry_date') else None
            medicine.reorder_level = int(request.form.get('reorder_level') or 10)
            
            db.session.commit()
            flash('Medicine updated successfully', 'success')
            return redirect(url_for('pharmacy'))
        
        return render_template('pharmacy/medicines_edit.html', medicine=medicine)
    
    @app.route('/inventory')
    @login_required
    def inventory():
        medicines = Medicine.query.order_by(Medicine.medicine_name).all()
        
        low_stock = [m for m in medicines if m.is_low_stock]
        expiring = [m for m in medicines if m.is_expiring_soon]
        
        return render_template('inventory/index.html', 
            medicines=medicines, 
            low_stock=low_stock,
            expiring=expiring)
    
    @app.route('/inventory/purchases')
    @login_required
    def inventory_purchases():
        purchases = Purchase.query.order_by(Purchase.purchase_date.desc()).all()
        return render_template('inventory/purchases.html', purchases=purchases)
    
    @app.route('/inventory/purchases/add', methods=['GET', 'POST'])
    @login_required
    def inventory_purchases_add():
        if request.method == 'POST':
            supplier_id = request.form.get('supplier_id', type=int)
            
            last_purchase = Purchase.query.order_by(Purchase.id.desc()).first()
            new_id = (last_purchase.id + 1) if last_purchase else 1
            invoice_number = f"PO{date.today().strftime('%Y%m%d')}{new_id:04d}"
            
            purchase = Purchase(
                supplier_id=supplier_id,
                invoice_number=invoice_number,
                notes=request.form.get('notes'),
                created_by=current_user.id
            )
            db.session.add(purchase)
            db.session.flush()
            
            medicine_ids = request.form.getlist('medicine_id[]')
            quantities = request.form.getlist('quantity[]')
            rates = request.form.getlist('rate[]')
            
            total_amount = 0
            for i, medicine_id in enumerate(medicine_ids):
                if medicine_id:
                    quantity = int(quantities[i]) if i < len(quantities) else 0
                    rate = float(rates[i]) if i < len(rates) else 0
                    amount = quantity * rate
                    total_amount += amount
                    
                    medicine = Medicine.query.get(medicine_id)
                    
                    item = PurchaseItem(
                        purchase_id=purchase.id,
                        medicine_id=medicine_id,
                        quantity=quantity,
                        rate=rate,
                        amount=amount,
                        batch_number=request.form.get(f'batch_{i}'),
                        expiry_date=datetime.strptime(request.form.get(f'expiry_{i}'), '%Y-%m-%d').date() if request.form.get(f'expiry_{i}') else None
                    )
                    db.session.add(item)
                    
                    if medicine:
                        medicine.quantity += quantity
                        if item.batch_number:
                            medicine.batch_number = item.batch_number
                        if item.expiry_date:
                            medicine.expiry_date = item.expiry_date
            
            purchase.total_amount = total_amount
            purchase.status = 'completed'
            
            db.session.commit()
            
            flash(f'Purchase order created: {invoice_number}', 'success')
            return redirect(url_for('inventory_purchases'))
        
        suppliers = Supplier.query.filter_by(is_active=True).all()
        medicines = Medicine.query.order_by(Medicine.medicine_name).all()
        
        return render_template('inventory/purchases_add.html', suppliers=suppliers, medicines=medicines)
    
    @app.route('/inventory/suppliers')
    @login_required
    def inventory_suppliers():
        suppliers = Supplier.query.filter_by(is_active=True).all()
        return render_template('inventory/suppliers.html', suppliers=suppliers)
    
    @app.route('/inventory/suppliers/add', methods=['GET', 'POST'])
    @login_required
    def inventory_suppliers_add():
        if request.method == 'POST':
            supplier = Supplier(
                supplier_name=request.form.get('supplier_name'),
                contact_person=request.form.get('contact_person'),
                phone=request.form.get('phone'),
                email=request.form.get('email'),
                address=request.form.get('address')
            )
            db.session.add(supplier)
            db.session.commit()
            
            flash('Supplier added successfully', 'success')
            return redirect(url_for('inventory_suppliers'))
        
        return render_template('inventory/suppliers_add.html')
    
    @app.route('/prescriptions')
    @login_required
    def prescriptions():
        patient_id = request.args.get('patient_id', type=int)
        
        query = Prescription.query
        if patient_id:
            query = query.filter_by(patient_id=patient_id)
        
        prescriptions_list = query.order_by(Prescription.prescription_date.desc()).all()
        patients = Patient.query.order_by(Patient.first_name).all()
        
        return render_template('prescriptions/list.html', prescriptions=prescriptions_list, patients=patients)
    
    @app.route('/prescriptions/add', methods=['GET', 'POST'])
    @login_required
    def prescriptions_add():
        if request.method == 'POST':
            patient_id = request.form.get('patient_id', type=int)
            doctor_id = request.form.get('doctor_id', type=int)
            
            prescription = Prescription(
                patient_id=patient_id,
                doctor_id=doctor_id,
                chief_complaint=request.form.get('chief_complaint'),
                notes=request.form.get('notes')
            )
            db.session.add(prescription)
            db.session.flush()
            
            medicine_names = request.form.getlist('medicine_name[]')
            dosages = request.form.getlist('dosage[]')
            frequencies = request.form.getlist('frequency[]')
            durations = request.form.getlist('duration[]')
            instructions_list = request.form.getlist('instructions[]')
            
            for i, medicine_name in enumerate(medicine_names):
                if medicine_name:
                    item = PrescriptionItem(
                        prescription_id=prescription.id,
                        medicine_name=medicine_name,
                        dosage=dosages[i] if i < len(dosages) else '',
                        frequency=frequencies[i] if i < len(frequencies) else '',
                        duration=durations[i] if i < len(durations) else '',
                        instructions=instructions_list[i] if i < len(instructions_list) else ''
                    )
                    db.session.add(item)
            
            db.session.commit()
            
            flash('Prescription created successfully', 'success')
            return redirect(url_for('prescriptions_view', id=prescription.id))
        
        patient_id = request.args.get('patient_id', type=int)
        patients = Patient.query.order_by(Patient.first_name).all()
        doctors = Doctor.query.filter_by(is_active=True).all()
        
        return render_template('prescriptions/add.html', patients=patients, doctors=doctors, selected_patient=patient_id)
    
    @app.route('/prescriptions/<int:id>')
    @login_required
    def prescriptions_view(id):
        prescription = Prescription.query.get_or_404(id)
        return render_template('prescriptions/view.html', prescription=prescription)
    
    @app.route('/prescriptions/<int:id>/print')
    @login_required
    def prescriptions_print(id):
        prescription = Prescription.query.get_or_404(id)
        return render_template('prescriptions/print.html', prescription=prescription)
    
    @app.route('/prescriptions/<int:id>/to-bill', methods=['GET', 'POST'])
    @login_required
    def prescriptions_to_bill(id):
        prescription = Prescription.query.get_or_404(id)
        
        if request.method == 'POST':
            patient_id = request.form.get('patient_id', type=int)
            
            last_bill = Bill.query.order_by(Bill.id.desc()).first()
            new_id = (last_bill.id + 1) if last_bill else 1
            bill_number = f"PN{date.today().strftime('%Y%m%d')}{new_id:04d}"
            
            total_amount = 0
            bill = Bill(
                bill_number=bill_number,
                patient_id=patient_id,
                bill_type='PHARMACY',
                total_amount=0,
                net_amount=0,
                created_by=current_user.id
            )
            db.session.add(bill)
            db.session.flush()
            
            for item in prescription.items:
                medicine = Medicine.query.filter_by(medicine_name=item.medicine_name).first()
                if medicine and medicine.quantity > 0:
                    rate = medicine.price
                    quantity = 1
                    amount = quantity * rate
                    total_amount += amount
                    
                    bill_item = BillItem(
                        bill_id=bill.id,
                        item_name=medicine.medicine_name,
                        item_type='MEDICINE',
                        item_id=medicine.id,
                        quantity=quantity,
                        rate=rate,
                        amount=amount
                    )
                    db.session.add(bill_item)
                    
                    medicine.quantity -= quantity
            
            discount_percent = float(request.form.get('discount_percent') or 0)
            discount = total_amount * discount_percent / 100
            net_amount = total_amount - discount
            
            bill.total_amount = total_amount
            bill.discount = discount
            bill.discount_percent = discount_percent
            bill.net_amount = net_amount
            bill.payment_mode = request.form.get('payment_mode')
            
            if net_amount == 0:
                bill.status = 'paid'
            
            db.session.commit()
            
            flash(f'Pharmacy bill created from prescription', 'success')
            return redirect(url_for('billing_view', id=bill.id))
        
        return render_template('prescriptions/to_bill.html', prescription=prescription)
    
    @app.route('/reports')
    @login_required
    def reports():
        return render_template('reports/index.html')
    
    @app.route('/reports/daily')
    @login_required
    def reports_daily():
        report_date = request.args.get('date', date.today())
        if isinstance(report_date, str):
            report_date = datetime.strptime(report_date, '%Y-%m-%d').date()
        
        bills = Bill.query.filter(
            db.func.date(Bill.created_at) == report_date,
            Bill.status == 'paid'
        ).all()
        
        total_revenue = sum(b.net_amount for b in bills)
        opd_bills = [b for b in bills if b.bill_type == 'OPD']
        lab_bills = [b for b in bills if b.bill_type == 'LAB']
        pharmacy_bills = [b for b in bills if b.bill_type == 'PHARMACY']
        
        opd_revenue = sum(b.net_amount for b in opd_bills)
        lab_revenue = sum(b.net_amount for b in lab_bills)
        pharmacy_revenue = sum(b.net_amount for b in pharmacy_bills)
        
        expenses = Expense.query.filter_by(date=report_date).all()
        total_expenses = sum(e.amount for e in expenses)
        
        return render_template('reports/daily.html',
            report_date=report_date,
            bills=bills,
            total_revenue=total_revenue,
            opd_revenue=opd_revenue,
            lab_revenue=lab_revenue,
            pharmacy_revenue=pharmacy_revenue,
            expenses=expenses,
            total_expenses=total_expenses)
    
    @app.route('/reports/doctor')
    @login_required
    def reports_doctor():
        date_from = request.args.get('date_from', (date.today() - timedelta(days=30)))
        date_to = request.args.get('date_to', date.today())
        
        if isinstance(date_from, str):
            date_from = datetime.strptime(date_from, '%Y-%m-%d').date()
        if isinstance(date_to, str):
            date_to = datetime.strptime(date_to, '%Y-%m-%d').date()
        
        doctors = Doctor.query.filter_by(is_active=True).all()
        
        doctor_revenue = []
        for doctor in doctors:
            bills = Bill.query.join(BillItem).filter(
                Bill.bill_type == 'OPD',
                Bill.status == 'paid',
                db.func.date(Bill.created_at) >= date_from,
                db.func.date(Bill.created_at) <= date_to
            ).all()
            
            revenue = sum(b.net_amount for b in bills)
            doctor_revenue.append({
                'doctor': doctor,
                'revenue': revenue,
                'bill_count': len(bills)
            })
        
        return render_template('reports/doctor.html',
            doctor_revenue=doctor_revenue,
            date_from=date_from,
            date_to=date_to)
    
    @app.route('/reports/patient-visits')
    @login_required
    def reports_patient_visits():
        date_from = request.args.get('date_from', (date.today() - timedelta(days=30)))
        date_to = request.args.get('date_to', date.today())
        
        if isinstance(date_from, str):
            date_from = datetime.strptime(date_from, '%Y-%m-%d').date()
        if isinstance(date_to, str):
            date_to = datetime.strptime(date_to, '%Y-%m-%d').date()
        
        patients = Patient.query.filter(
            db.func.date(Patient.created_at) >= date_from,
            db.func.date(Patient.created_at) <= date_to
        ).all()
        
        return render_template('reports/patient_visits.html',
            patients=patients,
            date_from=date_from,
            date_to=date_to)
    
    @app.route('/expenses')
    @login_required
    def expenses():
        if current_user.role != 'admin':
            flash('Access denied', 'error')
            return redirect(url_for('dashboard'))
        
        expenses_list = Expense.query.order_by(Expense.date.desc()).all()
        return render_template('expenses.html', expenses=expenses_list)
    
    @app.route('/expenses/add', methods=['GET', 'POST'])
    @login_required
    def expenses_add():
        if current_user.role != 'admin':
            flash('Access denied', 'error')
            return redirect(url_for('dashboard'))
        
        if request.method == 'POST':
            expense = Expense(
                category=request.form.get('category'),
                amount=float(request.form.get('amount')),
                description=request.form.get('description'),
                date=datetime.strptime(request.form.get('date'), '%Y-%m-%d').date() if request.form.get('date') else date.today(),
                created_by=current_user.id
            )
            db.session.add(expense)
            db.session.commit()
            
            flash('Expense added successfully', 'success')
            return redirect(url_for('expenses'))
        
        return render_template('expenses_add.html')
    
    @app.route('/settings/users')
    @login_required
    def settings_users():
        if current_user.role != 'admin':
            flash('Access denied', 'error')
            return redirect(url_for('dashboard'))
        
        users = User.query.all()
        return render_template('settings/users.html', users=users)
    
    @app.route('/settings/users/add', methods=['GET', 'POST'])
    @login_required
    def settings_users_add():
        if current_user.role != 'admin':
            flash('Access denied', 'error')
            return redirect(url_for('dashboard'))
        
        if request.method == 'POST':
            user = User(
                username=request.form.get('username'),
                email=request.form.get('email'),
                role=request.form.get('role'),
                full_name=request.form.get('full_name')
            )
            user.set_password(request.form.get('password'))
            db.session.add(user)
            db.session.commit()
            
            flash('User created successfully', 'success')
            return redirect(url_for('settings_users'))
        
        return render_template('settings/users_add.html')
    
    @app.route('/api/patients/search')
    @login_required
    def api_patients_search():
        query = request.args.get('q', '')
        patients = Patient.query.filter(
            (Patient.patient_id.ilike(f'%{query}%')) |
            (Patient.first_name.ilike(f'%{query}%')) |
            (Patient.last_name.ilike(f'%{query}%')) |
            (Patient.phone.ilike(f'%{query}%'))
        ).limit(10).all()
        
        return jsonify([{
            'id': p.id,
            'patient_id': p.patient_id,
            'name': p.full_name,
            'phone': p.phone
        } for p in patients])
    
    @app.route('/api/medicines/search')
    @login_required
    def api_medicines_search():
        query = request.args.get('q', '')
        medicines = Medicine.query.filter(
            (Medicine.medicine_name.ilike(f'%{query}%')) |
            (Medicine.generic_name.ilike(f'%{query}%'))
        ).filter(Medicine.quantity > 0).limit(10).all()
        
        return jsonify([{
            'id': m.id,
            'name': m.medicine_name,
            'generic_name': m.generic_name,
            'price': m.price,
            'stock': m.quantity
        } for m in medicines])
    
    @app.route('/api/doctor/schedule/<int:id>')
    @login_required
    def api_doctor_schedule(id):
        doctor = Doctor.query.get_or_404(id)
        return jsonify({
            'name': doctor.full_name,
            'department': doctor.department,
            'fee': doctor.consultation_fee,
            'schedule': doctor.schedule
        })


def log_audit(user_id, action, table_name, record_id, details):
    log = AuditLog(
        user_id=user_id,
        action=action,
        table_name=table_name,
        record_id=record_id,
        details=details
    )
    db.session.add(log)
    db.session.commit()


def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not current_user.is_authenticated:
            return redirect(url_for('login', next=request.url))
        return f(*args, **kwargs)
    return decorated_function


from flask_login import current_user, login_user, logout_user, login_required as flask_login_required


app = create_app()


if __name__ == '__main__':
    os.makedirs('database', exist_ok=True)
    os.makedirs('uploads/documents', exist_ok=True)
    os.makedirs('uploads/reports', exist_ok=True)
    os.makedirs('uploads/bills', exist_ok=True)
    
    with app.app_context():
        db.create_all()
        
        if not User.query.filter_by(username='admin').first():
            admin = User(
                username='admin',
                email='admin@snbhospital.com',
                role='admin',
                full_name='Administrator'
            )
            admin.set_password('admin123')
            db.session.add(admin)
            
            reception = User(
                username='reception',
                email='reception@snbhospital.com',
                role='reception',
                full_name='Reception Desk'
            )
            reception.set_password('reception123')
            db.session.add(reception)
            
            db.session.commit()
            print("Default users created: admin/admin123, reception/reception123")
    
    app.run(debug=True, host='0.0.0.0', port=5000)
