# -*- coding: utf-8 -*-
{
    'name': 'Ethelco ZKTeco Attendance',
    'version': '18.0.1.0.0',
    'category': 'Human Resources/Attendances',
    'summary': 'Integrate ZKTeco Biometric Devices with Odoo Attendance via ADMS Push & Socket (pyzk)',
    'description': """
ZKTeco Biometric Device Integration with Odoo 18 Attendance
===========================================================
* Real-time ADMS Cloud Server Push protocol support (/iclock/cdata)
* Standalone direct socket communication (TCP/UDP via pyzk)
* Automated attendance synchronization into native hr.attendance
* Biometric Device Manager menu inside Attendance application
* Work Policies & Shift Management (Day, Night / Cross-Midnight)
* Automatic Weekly Shift Rotation between employee teams (e.g. 3 Day, 3 Night)
* Shift-aware Overtime (OT) tracking, calculation, and approval workflow
* Daily absenteeism detection and rate analytics against working calendars
* Comprehensive attendance, overtime, and absenteeism summary reports
    """,
    'author': 'TopTech',
    'website': 'https://www.toptech-world.com',
    'depends': [
        'base',
        'mail',
        'hr',
        'hr_attendance',
        'hr_contract',
        'resource',
        'hr_payroll',
        'hr_holidays',
    ],
    'data': [
        'security/zkteco_security.xml',
        'security/ir.model.access.csv',
        'data/ir_cron_data.xml',
        'views/zk_shift_views.xml',
        'views/zk_device_views.xml',
        'views/zk_attendance_log_views.xml',
        'views/zk_device_user_views.xml',
        'views/hr_employee_views.xml',
        'views/zk_generate_absent_wizard_views.xml',
        'views/hr_attendance_views.xml',
        'views/hr_overtime_views.xml',
        'views/hr_absenteeism_views.xml',
        'views/hr_contract_views.xml',
        'views/hr_payslip_views.xml',
        'views/zk_approval_views.xml',
        'views/zk_attendance_report_wizard_views.xml',
        'views/res_config_settings_views.xml',
        'views/zk_menu_views.xml',
        'report/reports.xml',
        'report/report_attendance_summary.xml',
    ],
    'images': ['static/description/icon.png'],
    'external_dependencies': {'python': ['pyzk']},
    'installable': True,
    'application': True,
    'auto_install': False,
    'license': 'LGPL-3',
}

