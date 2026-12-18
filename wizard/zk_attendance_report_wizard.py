# -*- coding: utf-8 -*-
from datetime import date, datetime, timedelta
from dateutil.relativedelta import relativedelta
from odoo import models, fields, api, _
from odoo.exceptions import UserError


class ZkAttendanceReportWizard(models.TransientModel):
    _name = 'zk.attendance.report.wizard'
    _description = 'Biometric Attendance & OT Summary Wizard'

    def _default_start_date(self):
        today = fields.Date.today()
        return today.replace(day=1)

    start_date = fields.Date(string='Start Date', required=True, default=_default_start_date)
    end_date = fields.Date(string='End Date', required=True, default=fields.Date.context_today)
    employee_ids = fields.Many2many('hr.employee', string='Filter Employees', help="Leave empty to include all employees.")
    department_ids = fields.Many2many('hr.department', string='Filter Departments', help="Leave empty to include all departments.")
    company_id = fields.Many2one('res.company', string='Company', default=lambda self: self.env.company)
    include_overtime = fields.Boolean(string='Include Overtime Analysis', default=True)
    include_absenteeism = fields.Boolean(string='Include Absenteeism Analysis', default=True)

    @api.constrains('start_date', 'end_date')
    def _check_dates(self):
        for wiz in self:
            if wiz.start_date and wiz.end_date and wiz.start_date > wiz.end_date:
                raise UserError(_("Start Date cannot be later than End Date!"))

    def action_print_pdf(self):
        """Trigger QWeb PDF report."""
        self.ensure_one()
        return self.env.ref('ethelco_zkteco_attendance.action_report_zk_attendance_summary').report_action(self)

    def action_view_attendance(self):
        """Open filtered tree view of attendance."""
        self.ensure_one()
        day_start = datetime.combine(self.start_date, datetime.min.time())
        day_end = datetime.combine(self.end_date, datetime.max.time())

        domain = [('check_in', '>=', day_start), ('check_in', '<=', day_end)]
        if self.employee_ids:
            domain.append(('employee_id', 'in', self.employee_ids.ids))
        elif self.department_ids:
            domain.append(('employee_id.department_id', 'in', self.department_ids.ids))

        return {
            'name': _("Attendance Summary (%s to %s)") % (self.start_date, self.end_date),
            'type': 'ir.actions.act_window',
            'res_model': 'hr.attendance',
            'view_mode': 'list,pivot,graph',
            'domain': domain,
        }
