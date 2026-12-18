# -*- coding: utf-8 -*-
from odoo import models, fields, api, _
from odoo.exceptions import ValidationError


class ZkShiftSchedule(models.Model):
    _name = 'zk.shift.schedule'
    _description = 'Employee Shift Roster & Schedule'
    _order = 'start_date desc, employee_id'

    name = fields.Char(string='Schedule Reference', compute='_compute_name', store=True)
    employee_id = fields.Many2one('hr.employee', string='Employee', required=True, index=True, ondelete='cascade')
    department_id = fields.Many2one('hr.department', string='Department', related='employee_id.department_id', store=True, readonly=True)
    group_id = fields.Many2one('zk.shift.group', string='Shift Rotation Group', index=True, ondelete='set null')
    shift_id = fields.Many2one('zk.shift', string='Assigned Shift', required=True, index=True)
    
    start_date = fields.Date(string='Start Date', required=True, index=True)
    end_date = fields.Date(string='End Date', required=True, index=True)
    
    is_night_shift = fields.Boolean(string='Night Shift', related='shift_id.is_night_shift', store=True, readonly=True)
    color = fields.Integer(string='Color', related='shift_id.color', readonly=True)
    
    state = fields.Selection([
        ('draft', 'Draft'),
        ('active', 'Active'),
        ('completed', 'Completed'),
        ('cancelled', 'Cancelled')
    ], string='Status', default='active', index=True, required=True)
    
    notes = fields.Text(string='Notes')
    company_id = fields.Many2one('res.company', string='Company', related='employee_id.company_id', store=True)

    @api.depends('employee_id', 'shift_id', 'start_date', 'end_date')
    def _compute_name(self):
        for rec in self:
            emp_name = rec.employee_id.name or _('Employee')
            shift_name = rec.shift_id.name or _('Shift')
            dates = ""
            if rec.start_date and rec.end_date:
                dates = " (%s - %s)" % (rec.start_date.strftime('%b %d'), rec.end_date.strftime('%b %d, %Y'))
            rec.name = f"{emp_name} - {shift_name}{dates}"

    @api.constrains('start_date', 'end_date')
    def _check_dates(self):
        for rec in self:
            if rec.start_date and rec.end_date and rec.start_date > rec.end_date:
                raise ValidationError(_("Schedule start date cannot be after end date!"))
