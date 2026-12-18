# -*- coding: utf-8 -*-
from odoo import models, fields, api, _
from odoo.exceptions import ValidationError


class HrEmployee(models.Model):
    _inherit = 'hr.employee'

    zk_user_id = fields.Char(
        string='Biometric PIN / ID',
        index=True,
        copy=False,
        help="Unique ID/PIN assigned to this employee on ZKTeco biometric devices."
    )
    zk_enabled = fields.Boolean(
        string='Biometric Attendance Active',
        default=True,
        help="Enable automatic attendance logging from ZKTeco biometric devices."
    )
    is_driver = fields.Boolean(
        string='Driver (Cross-Branch Punching)',
        default=False,
        help="Drivers can punch at any Ethelco machine, merged into one record using their own schedule and 10-min grace."
    )
    saturday_assigned = fields.Boolean(
        string='Back Office Saturday Assigned',
        default=False,
        help="If checked, Saturday is a scheduled workday for this Back Office employee."
    )
    zk_device_ids = fields.Many2many(
        'zk.device',
        'employee_zk_device_rel',
        'employee_id',
        'device_id',
        string='Assigned Biometric Devices',
        help="Devices where this employee is authorized to punch."
    )
    zk_log_count = fields.Integer(string='Biometric Punches', compute='_compute_zk_log_count')

    # Regular Work Policy (Applies to all employees)
    work_policy_id = fields.Many2one('zk.work.policy', string='Work Policy', index=True, tracking=True)

    # Shift Management (Kept separate: only for rotating shift workers)
    has_shift = fields.Boolean(
        string='Subject to Shift Rotation',
        default=False,
        tracking=True,
        help="Check only for employees who work on rotating day/night shifts. Regular staff leave this unchecked."
    )
    shift_group_id = fields.Many2one('zk.shift.group', string='Shift Rotation Group', index=True, tracking=True)
    current_shift_id = fields.Many2one('zk.shift', string='Current Active Shift', index=True, tracking=True)
    shift_schedule_ids = fields.One2many('zk.shift.schedule', 'employee_id', string='Shift Schedules')
    shift_schedule_count = fields.Integer(string='Shift Rosters', compute='_compute_shift_schedule_count')

    # Approval Tracking & Counters
    pending_ot_count = fields.Integer(
        string='Pending OT Records',
        compute='_compute_pending_approvals',
        search='_search_pending_ot_count'
    )
    pending_ot_hours = fields.Float(string='Pending OT Hours', compute='_compute_pending_approvals', digits=(6, 2))
    pending_absent_count = fields.Integer(
        string='Pending Absent Records',
        compute='_compute_pending_approvals',
        search='_search_pending_absent_count'
    )
    pending_absent_hours = fields.Float(string='Pending Absent Hours', compute='_compute_pending_approvals', digits=(6, 2))
    total_late_days = fields.Integer(
        string='Late Check-In Days',
        compute='_compute_pending_approvals',
        search='_search_total_late_days'
    )
    total_late_minutes = fields.Integer(string='Total Late Minutes', compute='_compute_pending_approvals')
    has_pending_approvals = fields.Boolean(
        string='Needs Approval',
        compute='_compute_pending_approvals',
        search='_search_has_pending_approvals',
        help="True if this employee has overtime or absent records pending manager approval."
    )

    pending_overtime_ids = fields.One2many(
        'zk.overtime',
        'employee_id',
        domain=[('state', '=', 'to_approve_manager')],
        string='Pending Overtime'
    )
    pending_absenteeism_ids = fields.One2many(
        'zk.absenteeism',
        'employee_id',
        domain=[('state', '=', 'to_approve')],
        string='Pending Absenteeism'
    )
    late_attendance_ids = fields.One2many(
        'hr.attendance',
        'employee_id',
        domain=[('late_minutes', '>', 0)],
        string='Late Check-Ins'
    )
    all_overtime_ids = fields.One2many('zk.overtime', 'employee_id', string='All Overtime')
    all_absenteeism_ids = fields.One2many('zk.absenteeism', 'employee_id', string='All Absenteeism')

    def _compute_zk_log_count(self):
        Log = self.env['zk.attendance.log']
        for emp in self:
            emp.zk_log_count = Log.search_count([('employee_id', '=', emp.id)])

    def _compute_shift_schedule_count(self):
        Schedule = self.env['zk.shift.schedule']
        for emp in self:
            emp.shift_schedule_count = Schedule.search_count([('employee_id', '=', emp.id)])

    @api.constrains('zk_user_id', 'company_id')
    def _check_zk_user_id_unique(self):
        for emp in self:
            if emp.zk_user_id:
                domain = [
                    ('zk_user_id', '=', emp.zk_user_id),
                    ('id', '!=', emp.id),
                    ('company_id', '=', emp.company_id.id)
                ]
                if self.search_count(domain) > 0:
                    raise ValidationError(_("Biometric PIN / ID '%s' is already assigned to another employee in this company!") % emp.zk_user_id)

    def action_view_biometric_logs(self):
        """View raw punch logs for this employee."""
        self.ensure_one()
        return {
            'name': _("Biometric Logs - %s") % self.name,
            'type': 'ir.actions.act_window',
            'res_model': 'zk.attendance.log',
            'view_mode': 'list,form',
            'domain': [('employee_id', '=', self.id)],
            'context': {'default_employee_id': self.id}
        }

    def write(self, vals):
        res = super(HrEmployee, self).write(vals)
        if 'work_policy_id' in vals:
            for emp in self:
                if emp.work_policy_id and emp.id not in emp.work_policy_id.employee_ids.ids:
                    emp.work_policy_id.write({'employee_ids': [(4, emp.id)]})
        return res

    def action_view_shift_schedules(self):
        """View shift history and roster for this employee."""
        self.ensure_one()
        return {
            'name': _("Shift Schedule History - %s") % self.name,
            'type': 'ir.actions.act_window',
            'res_model': 'zk.shift.schedule',
            'view_mode': 'list,form',
            'domain': [('employee_id', '=', self.id)],
            'context': {'default_employee_id': self.id}
        }

    def get_shift_for_date(self, target_date=None):
        """
        Find the assigned shift for this employee on target_date.
        Returns False if the employee is not subject to shift rotation (regular employee).
        """
        self.ensure_one()
        if not self.has_shift:
            return False

        if not target_date:
            target_date = fields.Date.today()
        elif isinstance(target_date, str):
            target_date = fields.Date.from_string(target_date)

        schedule = self.env['zk.shift.schedule'].search([
            ('employee_id', '=', self.id),
            ('start_date', '<=', target_date),
            ('end_date', '>=', target_date),
            ('state', 'in', ('active', 'completed'))
        ], limit=1, order='id desc')

        if schedule and schedule.shift_id:
            return schedule.shift_id

        if self.current_shift_id:
            return self.current_shift_id

        if self.shift_group_id and self.shift_group_id.current_shift_id:
            return self.shift_group_id.current_shift_id

        return False

    def _compute_pending_approvals(self):
        Overtime = self.env['zk.overtime']
        Absenteeism = self.env['zk.absenteeism']
        Attendance = self.env['hr.attendance']
        for emp in self:
            pending_ot = Overtime.search([
                ('employee_id', '=', emp.id),
                ('state', '=', 'to_approve_manager')
            ])
            emp.pending_ot_count = len(pending_ot)
            emp.pending_ot_hours = sum(pending_ot.mapped('overtime_hours'))

            pending_abs = Absenteeism.search([
                ('employee_id', '=', emp.id),
                ('state', '=', 'to_approve')
            ])
            emp.pending_absent_count = len(pending_abs)
            emp.pending_absent_hours = sum(pending_abs.mapped('working_hours_lost'))

            late_atts = Attendance.search([
                ('employee_id', '=', emp.id),
                ('late_minutes', '>', 0)
            ])
            emp.total_late_days = len(late_atts)
            emp.total_late_minutes = sum(late_atts.mapped('late_minutes'))

            emp.has_pending_approvals = (emp.pending_ot_count > 0 or emp.pending_absent_count > 0)

    def _search_has_pending_approvals(self, operator, value):
        ot_emp_ids = self.env['zk.overtime'].search([('state', '=', 'to_approve_manager')]).mapped('employee_id.id')
        abs_emp_ids = self.env['zk.absenteeism'].search([('state', '=', 'to_approve')]).mapped('employee_id.id')
        pending_emp_ids = list(set(ot_emp_ids + abs_emp_ids))
        if operator in ('=', '!=') and value is True:
            return [('id', 'in' if operator == '=' else 'not in', pending_emp_ids)]
        elif operator in ('=', '!=') and value is False:
            return [('id', 'not in' if operator == '=' else 'in', pending_emp_ids)]
        return [('id', 'in', pending_emp_ids)]

    def _search_pending_ot_count(self, operator, value):
        ot_emp_ids = self.env['zk.overtime'].search([('state', '=', 'to_approve_manager')]).mapped('employee_id.id')
        if (operator in ('>', '>=') and value == 0) or (operator == '!=' and value == 0):
            return [('id', 'in', ot_emp_ids)]
        elif (operator in ('<=', '=') and value == 0):
            return [('id', 'not in', ot_emp_ids)]
        return [('id', 'in', ot_emp_ids)]

    def _search_pending_absent_count(self, operator, value):
        abs_emp_ids = self.env['zk.absenteeism'].search([('state', '=', 'to_approve')]).mapped('employee_id.id')
        if (operator in ('>', '>=') and value == 0) or (operator == '!=' and value == 0):
            return [('id', 'in', abs_emp_ids)]
        elif (operator in ('<=', '=') and value == 0):
            return [('id', 'not in', abs_emp_ids)]
        return [('id', 'in', abs_emp_ids)]

    def _search_total_late_days(self, operator, value):
        late_emp_ids = self.env['hr.attendance'].search([('late_minutes', '>', 0)]).mapped('employee_id.id')
        if (operator in ('>', '>=') and value == 0) or (operator == '!=' and value == 0):
            return [('id', 'in', late_emp_ids)]
        elif (operator in ('<=', '=') and value == 0):
            return [('id', 'not in', late_emp_ids)]
        return [('id', 'in', late_emp_ids)]


    def action_approve_all_pending_ot(self):
        """Approve all pending overtime records for this employee."""
        for emp in self:
            emp.pending_overtime_ids.action_manager_approve()
        return True

    def action_approve_all_pending_absent(self):
        """Approve all pending absenteeism records for this employee."""
        for emp in self:
            emp.pending_absenteeism_ids.action_manager_approve()
        return True

    def action_approve_all_pending(self):
        """Approve both OT and Absent records for this employee."""
        self.action_approve_all_pending_ot()
        self.action_approve_all_pending_absent()
        return True

    def action_reject_all_pending(self):
        """Reject all pending OT and Absent records for this employee."""
        for emp in self:
            emp.pending_overtime_ids.action_refuse()
            emp.pending_absenteeism_ids.action_refuse()
        return True

    def action_view_pending_ot(self):
        self.ensure_one()
        return {
            'name': _("Pending Overtime - %s") % self.name,
            'type': 'ir.actions.act_window',
            'res_model': 'zk.overtime',
            'view_mode': 'list,form',
            'domain': [('employee_id', '=', self.id), ('state', '=', 'to_approve_manager')],
            'context': {'default_employee_id': self.id}
        }

    def action_view_pending_absent(self):
        self.ensure_one()
        return {
            'name': _("Pending Absenteeism - %s") % self.name,
            'type': 'ir.actions.act_window',
            'res_model': 'zk.absenteeism',
            'view_mode': 'list,form',
            'domain': [('employee_id', '=', self.id), ('state', '=', 'to_approve')],
            'context': {'default_employee_id': self.id}
        }

    def action_view_late_attendances(self):
        self.ensure_one()
        return {
            'name': _("Late Check-Ins - %s") % self.name,
            'type': 'ir.actions.act_window',
            'res_model': 'hr.attendance',
            'view_mode': 'list,form',
            'domain': [('employee_id', '=', self.id), ('late_minutes', '>', 0)],
            'context': {'default_employee_id': self.id}
        }
