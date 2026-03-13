# SNB Hospital Management and Billing Software - Specification

## 1. Project Overview
- **Project Name**: SNB Hospital Management and Billing Software
- **Type**: Full-stack Web Application
- **Core Functionality**: Complete hospital management system with patient management, billing, lab, pharmacy, and reporting
- **Target Users**: Hospital administrators, receptionists, doctors, lab technicians, pharmacists

## 2. Tech Stack
- **Backend**: Flask (Python)
- **ORM**: SQLAlchemy
- **Database**: SQLite (PostgreSQL-ready)
- **Frontend**: HTML, CSS, JavaScript
- **CSS Framework**: Tailwind CSS
- **PDF Generation**: ReportLab

## 3. Project Structure
```
hospital_billing/
├── app.py
├── config.py
├── models.py
├── extensions.py
├── requirements.txt
├── templates/
│   ├── base.html
│   ├── login.html
│   ├── dashboard.html
│   ├── patients/
│   ├── doctors/
│   ├── reception/
│   ├── billing/
│   ├── lab/
│   ├── pharmacy/
│   ├── inventory/
│   ├── prescriptions/
│   └── reports/
├── static/
│   ├── css/
│   ├── js/
│   └── images/
├── uploads/
│   ├── documents/
│   ├── reports/
│   └── bills/
└── database/
```

## 4. User Roles
- **Admin**: Full access to all modules
- **Reception**: Patient registration, appointments, queue management
- **Doctor**: Patient records, prescriptions, view appointments
- **Lab**: Lab test management, report upload
- **Pharmacy**: Medicine billing, inventory management

## 5. Database Models

### Users
- id, username, password_hash, role, email, created_at, is_active

### Patients
- id, patient_id (unique), first_name, last_name, gender, dob, phone, email, address, blood_group, emergency_contact, created_at

### Doctors
- id, doctor_id, first_name, last_name, department, specialization, consultation_fee, phone, email, schedule, is_active

### Appointments
- id, patient_id, doctor_id, appointment_date, appointment_time, status, token_number, created_by

### Tokens
- id, patient_id, doctor_id, token_number, date, status, called_at

### LabTests
- id, test_name, test_code, category, price, description, is_active

### LabReports
- id, appointment_id, test_id, patient_id, status, report_file, result, created_at

### Medicines
- id, medicine_name, generic_name, manufacturer, category, unit, price, batch_number, expiry_date, quantity, reorder_level

### Suppliers
- id, supplier_name, contact_person, phone, email, address

### Purchases
- id, supplier_id, invoice_number, purchase_date, total_amount, status

### Bills
- id, bill_number, patient_id, bill_type (OPD/LAB/PHARMACY), total_amount, discount, net_amount, payment_mode, status, created_at, created_by

### BillItems
- id, bill_id, item_name, item_type, quantity, rate, amount

### Payments
- id, bill_id, amount, payment_mode, transaction_id, payment_date

### Prescriptions
- id, patient_id, doctor_id, appointment_id, prescription_date, notes

### PrescriptionItems
- id, prescription_id, medicine_id, dosage, frequency, duration, instructions

### AuditLogs
- id, user_id, action, table_name, record_id, details, timestamp

### Expenses
- id, category, amount, description, date, created_by

## 6. UI/UX Requirements
- Responsive design (mobile-friendly)
- Keyboard shortcuts for navigation
- Fast loading (optimized queries)
- Clean, professional medical UI
- Sidebar navigation
- Search functionality everywhere
- Toast notifications
- Loading states

## 7. Acceptance Criteria
- All authentication flows work
- Role-based access control enforced
- Dashboard shows real-time stats
- Patient CRUD operations complete
- Doctor management complete
- Appointment/token system works
- Billing generates printable bills
- Lab reports can be uploaded/downloaded
- Pharmacy billing deducts stock
- Inventory alerts work
- Reports generate correctly
- PDF bills saved to uploads folder
