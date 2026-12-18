# -*- coding: utf-8 -*-
from datetime import datetime, timedelta
from odoo import models, fields, api, _
from odoo.exceptions import UserError


class ZkOvertime(models.Model):
    _name = 'zk.overtime'
    _description = 'Employee Overtime (OT) Record'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date desc, id desc'

    name = fields.Char(string='Reference', required=True, copy=False, readonly=True, default=lambda self: _('New'))
    employee_id = fields.Many2one('hr.employee', string='Employee', required=True, index=True, tracking=True)
    department_id = fields.Many2one('hr.department', string='Department', related='employee_id.department_id', store=True, readonly=True)
    manager_id = fields.Many2one('hr.employee', string='Manager', related='employee_id.parent_id', store=True, readonly=True)
    company_id = fields.Many2one('res.company', string='Company', related='employee_id.company_id', store=True)

    date = fields.Date(string='Date', required=True, default=fields.Date.context_today, tracking=True)
    shift_id = fields.Many2one('zk.shift', string='Assigned Shift', tracking=True)
    is_night_shift = fields.Boolean(string='Night Shift', related='shift_id.is_night_shift', store=True, readonly=True)
    attendance_id = fields.Many2one('hr.attendance', string='Linked Attendance', ondelete='set null')
    actual_hours = fields.Float(string='Actual Worked Hours', digits=(6, 2), readonly=True)
    standard_hours = fields.Float(string='Standard Shift / Daily Hours', digits=(6, 2), default=8.0, readonly=True)
    overtime_hours = fields.Float(string='Overtime Hours', digits=(6, 2), required=True, tracking=True)
    
    overtime_type = fields.Selection([
        ('weekday', 'Weekdays OT'),
        ('weekend', 'Weekends OT'),
        ('night', 'Night OT'),
        ('holiday', 'Holiday OT')
    ], string='Overtime Category', default='weekday', required=True, tracking=True,
       help="Assigned by Manager: Weekdays OT (1.5x), Weekends OT (2.0x), Night OT (1.75x), or Holiday OT (2.5x).")

    rate_multiplier = fields.Float(
        string='Rate Multiplier',
        default=1.5,
        digits=(4, 2),
        tracking=True,
        help="Rate multiplier assigned by manager (e.g. 1.5x for Weekdays, 2.0x for Weekends, 1.75x for Night, 2.5x for Holiday)."
    )
    payable_hours = fields.Float(string='Payable Equivalent Hours', compute='_compute_payable_hours', store=True)

    state = fields.Selection([
        ('draft', 'Draft'),
        ('to_approve_manager', 'Pending Manager Approval'),
        ('to_approve_hr', 'Pending HR Approval'),
        ('approved', 'Approved'),
        ('paid', 'Paid / Settled in Payroll'),
        ('refused', 'Refused')
    ], string='Status', default='draft', tracking=True, index=True)

    # Payroll Settlement tracking
    is_paid = fields.Boolean(string='Paid / Settled in Payroll', default=False, tracking=True, index=True)
    payslip_id = fields.Many2one('hr.payslip', string='Settled in Payslip', readonly=True, copy=False, index=True)
    paid_date = fields.Date(string='Payroll Payment Date', readonly=True, copy=False)
    previous_state = fields.Char(string='Previous State', copy=False)

    # Manager Approval tracking
    manager_approved_by = fields.Many2one('res.users', string='Manager Approved By', readonly=True, copy=False)
    manager_approval_date = fields.Datetime(string='Manager Approval Date', readonly=True, copy=False)

    # HR Approval tracking
    hr_approved_by = fields.Many2one('res.users', string='HR Approved By', readonly=True, copy=False)
    hr_approval_date = fields.Datetime(string='HR Approval Date', readonly=True, copy=False)

    refusal_reason = fields.Text(string='Refusal Reason')
    notes = fields.Text(string='Notes / Justification')

    _sql_constraints = [
        ('employee_date_unique', 'unique(employee_id, date)', 'Only one overtime record can be created per employee per date!')
    ]

    @api.model
    def create(self, vals):
        if vals.get('name', _('New')) == _('New'):
            vals['name'] = self.env['ir.sequence'].next_by_code('zk.overtime') or _('New')
        return super(ZkOvertime, self).create(vals)

    @api.onchange('overtime_type', 'employee_id')
    def _onchange_overtime_type(self):
        """Automatically suggest standard rate multiplier when category is changed."""
        for rec in self:
            policy = rec.employee_id.work_policy_id
            if rec.overtime_type == 'night':
                rec.rate_multiplier = policy.ot_rate_night if (policy and policy.ot_rate_night) else 1.75
            elif rec.overtime_type == 'weekend':
                rec.rate_multiplier = policy.ot_rate_weekend if (policy and policy.ot_rate_weekend) else 2.0
            elif rec.overtime_type == 'holiday':
                rec.rate_multiplier = policy.ot_rate_holiday if (policy and policy.ot_rate_holiday) else 2.5
            else:  # weekday
                rec.rate_multiplier = policy.ot_rate_day if (policy and policy.ot_rate_day) else 1.5

    @api.depends('overtime_hours', 'rate_multiplier')
    def _compute_payable_hours(self):
        for rec in self:
            mult = rec.rate_multiplier or 1.0
            rec.payable_hours = round(rec.overtime_hours * mult, 2)

    def action_submit(self):
        """Submit OT for Manager Review & Approval."""
        self.write({'state': 'to_approve_manager'})

    def _check_is_manager(self, employee):
        user = self.env.user
        if self.env.is_superuser() or user.id in (1, 2) or user.has_group('base.group_system'):
            return True
        user_employees = self.env['hr.employee'].search([('user_id', '=', user.id)])
        if not user_employees:
            return False
        return bool(
            employee.parent_id.id in user_employees.ids
            or (employee.parent_id and employee.parent_id.user_id.id == user.id)
            or (employee.department_id and employee.department_id.manager_id.id in user_employees.ids)
            or (employee.department_id and employee.department_id.manager_id.user_id.id == user.id)
        )

    def action_manager_approve(self):
        """Manager assigns/confirms OT category & rate, then forwards to HR."""
        for rec in self:
            if not self._check_is_manager(rec.employee_id):
                raise UserError(_("You are not authorized to approve overtime for %s. Only their direct manager or HR can approve.") % rec.employee_id.name)
            if not rec.overtime_type:
                raise UserError(_("Please assign the Overtime Category (Weekdays OT, Weekends OT, Night OT, or Holiday OT) before approving!"))
            if rec.rate_multiplier <= 0:
                raise UserError(_("Rate Multiplier must be greater than 0!"))
            rec.write({
                'state': 'to_approve_hr',
                'manager_approved_by': self.env.user.id,
                'manager_approval_date': fields.Datetime.now()
            })

    def action_hr_approve(self):
        """HR provides final approval."""
        for rec in self:
            rec.write({
                'state': 'approved',
                'hr_approved_by': self.env.user.id,
                'hr_approval_date': fields.Datetime.now()
            })

    def action_refuse(self):
        for rec in self:
            if not self._check_is_manager(rec.employee_id):
                raise UserError(_("You are not authorized to reject overtime for %s. Only their direct manager or HR can reject.") % rec.employee_id.name)
        self.write({'state': 'refused'})

    def action_reset_draft(self):
        self.write({
            'state': 'draft',
            'manager_approved_by': False,
            'manager_approval_date': False,
            'hr_approved_by': False,
            'hr_approval_date': False,
            'refusal_reason': False
        })

    @api.model
    def action_generate_daily_overtime(self, target_date=None):
        """Find attendances with overtime on target_date and create/update zk.overtime records."""
        if not target_date:
            target_date = fields.Date.today() - timedelta(days=1)
        elif isinstance(target_date, str):
            target_date = fields.Date.from_string(target_date)

        day_start = datetime.combine(target_date, datetime.min.time())
        day_end = datetime.combine(target_date, datetime.max.time())

        attendances = self.env['hr.attendance'].search([
            ('check_in', '>=', day_start),
            ('check_in', '<=', day_end),
            ('worked_hours', '>', 0)
        ])

        created_records = self.browse()
        for att in attendances:
            emp = att.employee_id
            policy = emp.work_policy_id

            if emp.has_shift:
                shift = att.shift_id or emp.get_shift_for_date(target_date)
                std_hours = shift.standard_hours if shift else 8.0
                is_night = shift.is_night_shift if shift else False
            else:
                shift = False
                std_hours = policy.standard_hours if policy else 8.0
                is_night = False

            if att.worked_hours > std_hours:
                ot_duration = round(att.worked_hours - std_hours, 2)
                
                # Overtime Category: Weekend (Saturday and Sunday) > Holiday > Night > Regular Weekday
                is_weekend = (target_date.weekday() in (5, 6))
                if is_weekend:
                    ot_type = 'weekend'
                    ot_rate = policy.ot_rate_weekend if policy and policy.ot_rate_weekend else 2.0
                elif is_night:
                    ot_type = 'night'
                    ot_rate = policy.ot_rate_night if policy and policy.ot_rate_night else 1.75
                else:
                    ot_type = 'weekday'
                    ot_rate = policy.ot_rate_day if policy and policy.ot_rate_day else 1.5

                existing = self.search([
                    ('employee_id', '=', emp.id),
                    ('date', '=', target_date)
                ], limit=1)

                vals = {
                    'employee_id': emp.id,
                    'date': target_date,
                    'shift_id': shift.id if shift else False,
                    'attendance_id': att.id,
                    'actual_hours': att.worked_hours,
                    'standard_hours': std_hours,
                    'overtime_hours': ot_duration,
                    'overtime_type': ot_type,
                    'rate_multiplier': ot_rate,
                }

                if existing:
                    if existing.state == 'draft':
                        existing.write(vals)
                else:
                    vals['state'] = 'to_approve_manager'
                    created_records |= self.create(vals)

        return len(created_records)
