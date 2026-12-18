# -*- coding: utf-8 -*-
from odoo import models, fields, api, _
from odoo.exceptions import ValidationError


class ZkWorkPolicy(models.Model):
    _name = 'zk.work.policy'
    _description = 'Regular Employee Work Policy'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'name'

    name = fields.Char(string='Policy Name', required=True, tracking=True)
    code = fields.Char(string='Policy Code', required=True, tracking=True)
    active = fields.Boolean(string='Active', default=True, tracking=True)
    company_id = fields.Many2one('res.company', string='Company', default=lambda self: self.env.company, required=True)
    description = fields.Text(string='Policy Description & Scope')

    # Regular Daily Working Schedule
    work_begins = fields.Float(
        string='Work Begins',
        required=True,
        default=8.0,
        help="Regular daily shift starting time in 24-hour format (e.g. 8.0 for 08:00)."
    )
    work_ends = fields.Float(
        string='Work Ends',
        required=True,
        default=17.0,
        help="Regular daily shift ending time in 24-hour format (e.g. 17.0 for 17:00)."
    )
    ot_begins = fields.Float(
        string='OT Begins',
        required=True,
        default=17.0,
        help="Time after which overtime starts accumulating (e.g. 17.0 for 17:00 or 17.5 for 17:30)."
    )

    standard_hours = fields.Float(string='Standard Daily Hours', default=8.0, digits=(6, 2), required=True)
    break_duration = fields.Float(string='Unpaid Break (Hours)', default=1.0, digits=(6, 2))

    # Attendance & Tolerance Rules
    grace_period_late = fields.Integer(
        string='Late Arrival Tolerance (Minutes)',
        default=15,
        help="Minutes after Work Begins before employee is marked late."
    )
    grace_period_early_exit = fields.Integer(
        string='Early Exit Tolerance (Minutes)',
        default=15,
        help="Minutes before Work Ends before attendance is flagged as early exit."
    )
    min_punch_interval = fields.Integer(
        string='Min Punch Interval (Minutes)',
        default=5,
        help="Ignore consecutive duplicate punches recorded within this interval."
    )
    auto_close_unclosed_hours = fields.Float(
        string='Max Open Shift Duration (Hours)',
        default=12.0,
        help="Auto-close attendance if employee forgets to checkout after this amount of hours."
    )

    # Overtime Multipliers
    enable_overtime = fields.Boolean(string='Enable Overtime Calculation', default=True, tracking=True)
    ot_rate_day = fields.Float(string='Regular Overtime Rate', default=1.5, help="Rate multiplier for regular overtime (e.g. 1.5x)")
    ot_rate_night = fields.Float(string='Night Shift OT Rate', default=1.75, help="Rate multiplier for night shifts (e.g. 1.75x)")
    ot_rate_weekend = fields.Float(string='Weekend OT Rate', default=2.0, help="Rate multiplier for weekend overtime (e.g. 2.0x)")
    ot_rate_holiday = fields.Float(string='Public Holiday OT Rate', default=2.5, help="Rate multiplier for public holidays (e.g. 2.5x)")
    ot_requires_approval = fields.Boolean(string='OT Requires Manager Approval', default=True)

    employee_ids = fields.Many2many(
        'hr.employee',
        'work_policy_employee_rel',
        'policy_id',
        'employee_id',
        string='Assigned Regular Employees'
    )
    employee_count = fields.Integer(string='Employees Count', compute='_compute_employee_count')

    _sql_constraints = [
        ('code_unique', 'unique(code, company_id)', 'Policy code must be unique per company!')
    ]

    @api.model
    def create(self, vals):
        policy = super(ZkWorkPolicy, self).create(vals)
        if policy.employee_ids:
            policy.employee_ids.write({'work_policy_id': policy.id})
        return policy

    def write(self, vals):
        res = super(ZkWorkPolicy, self).write(vals)
        if 'employee_ids' in vals:
            for policy in self:
                policy.employee_ids.write({'work_policy_id': policy.id})
                unassigned = self.env['hr.employee'].search([
                    ('work_policy_id', '=', policy.id),
                    ('id', 'not in', policy.employee_ids.ids)
                ])
                if unassigned:
                    unassigned.write({'work_policy_id': False})
        return res

    @api.constrains('work_begins', 'work_ends', 'ot_begins', 'standard_hours')
    def _check_schedule_hours(self):
        for rec in self:
            if not (0 <= rec.work_begins < 24) or not (0 <= rec.work_ends < 24) or not (0 <= rec.ot_begins < 24):
                raise ValidationError(_("Schedule hours must be between 00:00 and 23:59."))
            if rec.standard_hours <= 0:
                raise ValidationError(_("Standard working hours must be greater than 0."))

    def _compute_employee_count(self):
        for policy in self:
            policy.employee_count = len(policy.employee_ids)
