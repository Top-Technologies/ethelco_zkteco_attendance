# -*- coding: utf-8 -*-
import logging
from datetime import timedelta
from odoo import models, fields, api, _
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


class ZkShiftGroup(models.Model):
    _name = 'zk.shift.group'
    _description = 'Shift Rotation Group / Team'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'name'

    name = fields.Char(string='Group Name', required=True, tracking=True)
    active = fields.Boolean(string='Active', default=True, tracking=True)
    company_id = fields.Many2one('res.company', string='Company', default=lambda self: self.env.company, required=True)
    policy_id = fields.Many2one('zk.work.policy', string='Work Policy', tracking=True)

    employee_ids = fields.Many2many(
        'hr.employee',
        'shift_group_employee_rel',
        'group_id',
        'employee_id',
        string='Assigned Shift Workers'
    )
    employee_count = fields.Integer(string='Member Count', compute='_compute_employee_count')

    current_shift_id = fields.Many2one('zk.shift', string='Current Active Shift', required=True, tracking=True)
    current_shift_type = fields.Selection(related='current_shift_id.shift_type', string='Current Shift Category', readonly=True)
    next_shift_id = fields.Many2one('zk.shift', string='Next Shift (After Rotation)', required=True, tracking=True)
    
    paired_group_id = fields.Many2one(
        'zk.shift.group',
        string='Reciprocal Paired Group',
        help="Link with the counterpart group (e.g., Day Group paired with Night Group). When this group rotates, the paired group automatically rotates in reverse!"
    )

    auto_rotation = fields.Boolean(string='Enable Automatic Rotation', default=True, tracking=True)
    rotation_interval = fields.Selection([
        ('weekly', 'Weekly (Every 7 Days)'),
        ('biweekly', 'Bi-Weekly (Every 14 Days)'),
        ('monthly', 'Monthly')
    ], string='Rotation Frequency', default='weekly', required=True)

    rotation_weekday = fields.Selection([
        ('0', 'Monday (00:00)'),
        ('1', 'Tuesday (00:00)'),
        ('2', 'Wednesday (00:00)'),
        ('3', 'Thursday (00:00)'),
        ('4', 'Friday (00:00)'),
        ('5', 'Saturday (00:00)'),
        ('6', 'Sunday (00:00)')
    ], string='Rotation Changeover Day', default='0', required=True)

    last_rotation_date = fields.Date(string='Last Rotation Date', readonly=True, copy=False)
    next_rotation_date = fields.Date(string='Next Scheduled Rotation', compute='_compute_next_rotation_date', store=True, readonly=False)

    notes = fields.Text(string='Notes / Description')

    @api.model
    def create(self, vals):
        group = super(ZkShiftGroup, self).create(vals)
        if group.paired_group_id and group.paired_group_id.paired_group_id != group:
            group.paired_group_id.write({'paired_group_id': group.id})
        # Ensure assigned employees have has_shift = True
        for emp in group.employee_ids:
            emp.write({'has_shift': True, 'current_shift_id': group.current_shift_id.id, 'shift_group_id': group.id})
        return group

    def write(self, vals):
        res = super(ZkShiftGroup, self).write(vals)
        if 'paired_group_id' in vals:
            for group in self:
                if group.paired_group_id and group.paired_group_id.paired_group_id != group:
                    group.paired_group_id.write({'paired_group_id': group.id})
        if 'employee_ids' in vals or 'current_shift_id' in vals:
            for group in self:
                for emp in group.employee_ids:
                    emp_vals = {'has_shift': True, 'shift_group_id': group.id}
                    if group.current_shift_id:
                        emp_vals['current_shift_id'] = group.current_shift_id.id
                    emp.write(emp_vals)
        return res

    @api.depends('employee_ids')
    def _compute_employee_count(self):
        for group in self:
            group.employee_count = len(group.employee_ids)

    @api.depends('last_rotation_date', 'rotation_interval')
    def _compute_next_rotation_date(self):
        for group in self:
            if group.last_rotation_date:
                days = 7
                if group.rotation_interval == 'biweekly':
                    days = 14
                elif group.rotation_interval == 'monthly':
                    days = 30
                group.next_rotation_date = group.last_rotation_date + timedelta(days=days)
            else:
                today = fields.Date.today()
                days_ahead = (7 - today.weekday()) % 7
                if days_ahead == 0:
                    days_ahead = 7
                group.next_rotation_date = today + timedelta(days=days_ahead)

    def action_rotate_shift(self, rotate_paired=True):
        """
        Rotates current shift to next shift for this group.
        Updates all member employees and writes zk.shift.schedule records.
        """
        today = fields.Date.today()
        Schedule = self.env['zk.shift.schedule']

        for group in self:
            old_shift = group.current_shift_id
            new_shift = group.next_shift_id

            if not old_shift or not new_shift:
                raise UserError(_("Please configure both Current Shift and Next Shift for group '%s' before rotating.") % group.name)

            days = 7 if group.rotation_interval == 'weekly' else 14
            end_date = today + timedelta(days=days - 1)

            # Swap Current and Next
            group.write({
                'current_shift_id': new_shift.id,
                'next_shift_id': old_shift.id,
                'last_rotation_date': today,
                'next_rotation_date': today + timedelta(days=days)
            })

            # Update assigned employees & create roster entries
            for emp in group.employee_ids:
                emp.write({
                    'has_shift': True,
                    'current_shift_id': new_shift.id,
                    'shift_group_id': group.id,
                })

                # Close any existing active schedule
                active_schedules = Schedule.search([
                    ('employee_id', '=', emp.id),
                    ('state', '=', 'active'),
                    ('end_date', '>=', today)
                ])
                active_schedules.write({'state': 'completed'})

                # Create new weekly schedule
                Schedule.create({
                    'employee_id': emp.id,
                    'group_id': group.id,
                    'shift_id': new_shift.id,
                    'start_date': today,
                    'end_date': end_date,
                    'state': 'active',
                })

            group.message_post(
                body=_("<b>Shift Rotation Executed!</b><br/>"
                       "Group <b>%s</b> rotated from <b>%s</b> to <b>%s</b>.<br/>"
                       "<b>%d</b> employees updated for period %s to %s.") % (
                    group.name, old_shift.name, new_shift.name,
                    len(group.employee_ids), today, end_date
                )
            )

            # Reciprocally rotate paired group if configured
            if rotate_paired and group.paired_group_id and group.paired_group_id.id != group.id:
                if group.paired_group_id.last_rotation_date != today:
                    group.paired_group_id.action_rotate_shift(rotate_paired=False)

        return True

    @api.model
    def cron_rotate_weekly_shifts(self):
        """
        Scheduled action method to check and rotate all active groups due for rotation.
        """
        today = fields.Date.today()
        groups_to_rotate = self.search([
            ('active', '=', True),
            ('auto_rotation', '=', True),
            '|',
            ('next_rotation_date', '<=', today),
            ('next_rotation_date', '=', False)
        ])

        _logger.info("Cron: Checking weekly shift rotations... Found %d eligible groups.", len(groups_to_rotate))
        rotated_count = 0
        for group in groups_to_rotate:
            if group.last_rotation_date != today:
                group.action_rotate_shift()
                rotated_count += 1

        _logger.info("Cron: Finished shift rotation. Rotated %d groups.", rotated_count)
        return rotated_count
