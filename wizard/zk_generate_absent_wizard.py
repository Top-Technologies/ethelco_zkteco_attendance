# -*- coding: utf-8 -*-
from datetime import timedelta
from odoo import models, fields, api, _
from odoo.exceptions import UserError


class ZkGenerateAbsentWizard(models.TransientModel):
    _name = 'zk.generate.absent.wizard'
    _description = 'Generate Absent Attendance Records Wizard'

    def _default_start_date(self):
        today = fields.Date.today()
        # If today is Saturday or Sunday, default to Friday
        if today.weekday() == 6:
            return today - timedelta(days=2)
        elif today.weekday() == 5:
            return today - timedelta(days=1)
        return today

    start_date = fields.Date(string='Start Date', required=True, default=_default_start_date)
    end_date = fields.Date(string='End Date', required=True, default=_default_start_date)
    company_id = fields.Many2one('res.company', string='Company', default=lambda self: self.env.company, required=True)

    @api.constrains('start_date', 'end_date')
    def _check_dates(self):
        for wiz in self:
            if wiz.start_date and wiz.end_date and wiz.start_date > wiz.end_date:
                raise UserError(_("Start Date cannot be later than End Date!"))

    def action_generate(self):
        """Generate absent records for Mon-Fri within date range (strictly skips Saturday & Sunday)."""
        self.ensure_one()
        created_count = self.env['zk.absenteeism'].action_generate_absenteeism_range(
            self.start_date, self.end_date
        )

        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _("Generation Complete"),
                'message': _("Successfully generated/verified %d absent records between %s and %s (Weekends omitted).") % (
                    created_count, self.start_date, self.end_date
                ),
                'sticky': False,
                'type': 'success',
                'next': {
                    'name': _("Attendances"),
                    'type': 'ir.actions.act_window',
                    'res_model': 'hr.attendance',
                    'view_mode': 'list,form',
                    'domain': [
                        ('check_in', '>=', fields.Datetime.to_string(fields.Datetime.from_string(self.start_date))),
                        ('check_in', '<=', fields.Datetime.to_string(fields.Datetime.from_string(self.end_date) + timedelta(days=1)))
                    ]
                }
            }
        }
