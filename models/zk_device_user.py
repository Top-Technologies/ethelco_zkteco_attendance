# -*- coding: utf-8 -*-
from odoo import models, fields, api, _


class ZkDeviceUser(models.Model):
    _name = 'zk.device.user'
    _description = 'ZKTeco Device Enrolled User'
    _order = 'device_user_id asc'

    device_id = fields.Many2one('zk.device', string='Device', required=True, ondelete='cascade', index=True)
    device_user_id = fields.Char(string='Device PIN / User ID', required=True, index=True)
    name = fields.Char(string='Name on Machine', required=True)
    card_number = fields.Char(string='RFID Card Number')
    privilege = fields.Selection([
        ('0', 'Normal User'),
        ('2', 'Enroller'),
        ('6', 'Manager'),
        ('14', 'Super Admin')
    ], string='Privilege Level', default='0')
    employee_id = fields.Many2one('hr.employee', string='Linked Employee', index=True)
    company_id = fields.Many2one('res.company', string='Company', related='device_id.company_id', store=True)

    _sql_constraints = [
        ('device_user_unique', 'unique(device_id, device_user_id)', 'This user ID already exists for this device!')
    ]

    def action_link_employee(self):
        """Quick action to set the employee's biometric ID to match this device user."""
        self.ensure_one()
        if self.employee_id and self.device_user_id:
            self.employee_id.write({
                'zk_user_id': self.device_user_id,
                'zk_enabled': True
            })
            return {
                'type': 'ir.actions.client',
                'tag': 'display_notification',
                'params': {
                    'title': _("Employee Linked"),
                    'message': _("Employee '%s' mapped to Biometric PIN '%s'.") % (self.employee_id.name, self.device_user_id),
                    'sticky': False,
                    'type': 'success',
                }
            }
