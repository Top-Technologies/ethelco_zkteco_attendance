# -*- coding: utf-8 -*-
from datetime import datetime
from odoo import models, api, _


class ReportAttendanceSummary(models.AbstractModel):
    _name = 'report.ethelco_zkteco_attendance.report_attendance_summary_template'
    _table = 'dina_zk_attendance_summary_report'
    _description = 'Biometric Attendance & OT Summary Report Parser'

    @api.model
    def _get_report_values(self, docids, data=None):
        wizard = self.env['zk.attendance.report.wizard'].browse(docids)

        day_start = datetime.combine(wizard.start_date, datetime.min.time())
        day_end = datetime.combine(wizard.end_date, datetime.max.time())

        # Determine target employees
        if wizard.employee_ids:
            employees = wizard.employee_ids
        elif wizard.department_ids:
            employees = self.env['hr.employee'].search([
                ('department_id', 'in', wizard.department_ids.ids),
                ('active', '=', True)
            ])
        else:
            employees = self.env['hr.employee'].search([
                ('company_id', '=', wizard.company_id.id),
                ('active', '=', True)
            ])

        Attendance = self.env['hr.attendance']
        Overtime = self.env['zk.overtime']
        Absenteeism = self.env['zk.absenteeism']

        summary_data = []

        total_hours_all = 0.0
        total_ot_all = 0.0
        total_absent_all = 0

        for emp in employees:
            # 1. Attendances
            atts = Attendance.search([
                ('employee_id', '=', emp.id),
                ('check_in', '>=', day_start),
                ('check_in', '<=', day_end)
            ])
            worked_hours = sum(atts.mapped('worked_hours'))
            present_days = len(set(a.check_in.date() for a in atts if a.check_in))

            # 2. Overtime
            ots = Overtime.search([
                ('employee_id', '=', emp.id),
                ('date', '>=', wizard.start_date),
                ('date', '<=', wizard.end_date)
            ])
            ot_hours = sum(ots.mapped('overtime_hours'))

            # 3. Absenteeism
            absences = Absenteeism.search([
                ('employee_id', '=', emp.id),
                ('date', '>=', wizard.start_date),
                ('date', '<=', wizard.end_date),
                ('state', '=', 'unexcused')
            ])
            absent_days = len(absences)

            # Skip if completely inactive in period and filtering
            if not atts and not ots and not absences:
                continue

            summary_data.append({
                'employee_name': emp.name,
                'zk_pin': emp.zk_user_id or '-',
                'department': emp.department_id.name if emp.department_id else '-',
                'present_days': present_days,
                'worked_hours': round(worked_hours, 2),
                'ot_hours': round(ot_hours, 2),
                'absent_days': absent_days,
            })

            total_hours_all += worked_hours
            total_ot_all += ot_hours
            total_absent_all += absent_days

        return {
            'doc_ids': docids,
            'doc_model': 'zk.attendance.report.wizard',
            'wizard': wizard,
            'summary_data': summary_data,
            'total_hours_all': round(total_hours_all, 2),
            'total_ot_all': round(total_ot_all, 2),
            'total_absent_all': total_absent_all,
        }

