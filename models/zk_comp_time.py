# -*- coding: utf-8 -*-
from odoo import models, fields, api, _
from odoo.exceptions import ValidationError


class ZkPermissionRequest(models.Model):
    _name = 'zk.permission.request'
    _description = 'Short Permission Request'
    _order = 'date desc, id desc'

    employee_id = fields.Many2one('hr.employee', string='Employee', required=True, index=True)
    department_id = fields.Many2one('hr.department', related='employee_id.department_id', store=True)
    date = fields.Date(string='Date', required=True, default=fields.Date.context_today)
    minutes = fields.Integer(string='Duration (Minutes)', required=True, default=15)
    permission_type = fields.Selection([
        ('short_paid', 'Short Permission (15-20 min, Paid)'),
        ('annual_leave', 'Deduct from Annual Leave'),
        ('comp_time', 'Use Compensatory Time'),
        ('unpaid', 'Unpaid Permission'),
    ], string='Permission Type', default='short_paid', required=True)
    reason = fields.Text(string='Reason', required=True)
    state = fields.Selection([
        ('draft', 'Draft'),
        ('supervisor_approved', 'Supervisor Approved (Pending HR)'),
        ('approved', 'Approved by HR'),
        ('refused', 'Refused'),
    ], string='Status', default='draft', required=True, index=True)
    approved_by_id = fields.Many2one('res.users', string='Approved By', readonly=True)

    def action_supervisor_approve(self):
        self.write({'state': 'supervisor_approved'})

    def action_hr_approve(self):
        for rec in self:
            if rec.permission_type == 'comp_time':
                self.env['zk.comp.time.ledger'].create({
                    'employee_id': rec.employee_id.id,
                    'date': rec.date,
                    'entry_type': 'used',
                    'minutes': rec.minutes,
                    'reason': _("Used for permission: %s") % rec.reason,
                    'state': 'approved',
                })
            rec.write({'state': 'approved', 'approved_by_id': self.env.user.id})

    def action_refuse(self):
        self.write({'state': 'refused'})


class ZkCompTimeLedger(models.Model):
    _name = 'zk.comp.time.ledger'
    _description = 'Retail Compensatory Time Ledger (Non-Expiring 1:1)'
    _order = 'date desc, id desc'

    employee_id = fields.Many2one('hr.employee', string='Employee', required=True, index=True)
    date = fields.Date(string='Date', required=True, default=fields.Date.context_today)
    entry_type = fields.Selection([
        ('earned', 'Earned (+)'),
        ('used', 'Used (-)'),
    ], string='Type', required=True, default='earned')
    minutes = fields.Integer(string='Minutes', required=True)
    reason = fields.Text(string='Work-Related Reason', required=True)
    overtime_id = fields.Many2one('zk.overtime', string='Linked Overtime', readonly=True)
    state = fields.Selection([
        ('draft', 'Pending Approval'),
        ('approved', 'Approved'),
        ('refused', 'Refused'),
    ], string='Status', default='draft', required=True, index=True)
    approved_by_id = fields.Many2one('res.users', string='Approved By', readonly=True)

    @api.constrains('overtime_id', 'state')
    def _check_no_double_counting(self):
        for rec in self:
            if rec.overtime_id and rec.overtime_id.state == 'approved' and rec.state == 'approved':
                raise ValidationError(_("The same minutes cannot count as both payable Overtime and Compensatory Time."))

    def action_approve(self):
        self.write({'state': 'approved', 'approved_by_id': self.env.user.id})

    def action_refuse(self):
        self.write({'state': 'refused'})


class ZkHolidayRestDay(models.Model):
    _name = 'zk.holiday.rest.day'
    _description = 'Public Holiday Replacement Rest Day'
    _order = 'holiday_date desc, id desc'

    employee_id = fields.Many2one('hr.employee', string='Employee', required=True, index=True)
    holiday_date = fields.Date(string='Public Holiday Worked', required=True)
    holiday_name = fields.Char(string='Holiday Name', required=True)
    compensation_mode = fields.Selection([
        ('rest_day', 'Replacement Rest Day'),
        ('paid', 'Paid with Holiday Multiplier'),
    ], string='Compensation Mode', default='rest_day', required=True)
    replacement_date = fields.Date(string='Assigned Replacement Rest Date')
    state = fields.Selection([
        ('earned', 'Earned / Pending Assignment'),
        ('scheduled', 'Replacement Day Scheduled'),
        ('used', 'Taken / Paid'),
    ], string='Status', default='earned', required=True)
    notes = fields.Text(string='Management / HR Notes')
