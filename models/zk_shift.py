# -*- coding: utf-8 -*-
from datetime import datetime, timedelta
import pytz

from odoo import models, fields, api, _
from odoo.exceptions import ValidationError


class ZkShift(models.Model):
    _name = 'zk.shift'
    _description = 'Work Shift Definition'
    _order = 'name'

    name = fields.Char(string='Shift Name', required=True)
    code = fields.Char(string='Shift Code', required=True)
    shift_type = fields.Selection([
        ('day', 'Day Shift'),
        ('night', 'Night Shift'),
        ('custom', 'Custom Shift')
    ], string='Shift Category', default='day', required=True)
    schedule_category = fields.Selection([
        ('back_office', 'Back Office'),
        ('retail_shift_1', 'Retail Shift 1'),
        ('retail_shift_2', 'Retail Shift 2'),
        ('shop_opener', 'Weekday Shop Opener'),
        ('ho_cleaner', 'Head Office Cleaner'),
        ('branch_cleaner', 'CMC / Lebu Cleaner'),
        ('sunday_duty', 'Sunday Duty'),
        ('driver', 'Driver'),
    ], string='Schedule Type', default='back_office')
    no_late_early_penalty = fields.Boolean(
        string='No Late / Early Penalty',
        default=False,
        help="Check for cleaner schedules that must not count as late or early."
    )
    lunch_start = fields.Float(string='Lunch Start', default=12.5, help="Scheduled lunch out hour (24h format).")
    lunch_end = fields.Float(string='Lunch End', default=13.5, help="Scheduled lunch in hour (24h format).")

    # Shift Timing
    work_begins = fields.Float(
        string='Work Begins',
        required=True,
        default=8.0,
        help="Shift starting time in 24-hour format (e.g. 8.0 for 08:00, 20.0 for 20:00)."
    )
    work_ends = fields.Float(
        string='Work Ends',
        required=True,
        default=17.0,
        help="Shift ending time in 24-hour format (e.g. 17.0 for 17:00, 5.0 for 05:00 next day)."
    )
    ot_begins = fields.Float(
        string='OT Begins',
        required=True,
        default=17.0,
        help="Time after which overtime begins counting (e.g. 17.0 for 17:00, or 5.0 for 05:00)."
    )

    # Compatibility aliases
    start_hour = fields.Float(string='Start Hour', related='work_begins', readonly=False)
    end_hour = fields.Float(string='End Hour', related='work_ends', readonly=False)

    is_night_shift = fields.Boolean(
        string='Cross-Midnight / Night Shift',
        compute='_compute_is_night_shift',
        store=True,
        readonly=False,
        help="True if shift crosses midnight (Work Ends < Work Begins)."
    )

    standard_hours = fields.Float(string='Standard Working Hours', default=8.0, digits=(6, 2), required=True)
    break_duration = fields.Float(string='Break Duration (Hours)', default=1.0, digits=(6, 2))
    grace_period_late = fields.Integer(string='Late Tolerance (Minutes)', default=15, help="Minutes after Work Begins before late flag.")
    grace_period_early_exit = fields.Integer(string='Early Exit Tolerance (Minutes)', default=15)
    
    color = fields.Integer(string='Color Index', default=0)
    active = fields.Boolean(string='Active', default=True)
    company_id = fields.Many2one('res.company', string='Company', default=lambda self: self.env.company)

    _sql_constraints = [
        ('code_unique', 'unique(code, company_id)', 'Shift code must be unique per company!')
    ]

    @api.depends('work_begins', 'work_ends', 'shift_type')
    def _compute_is_night_shift(self):
        for rec in self:
            if rec.shift_type == 'night' or rec.work_ends < rec.work_begins:
                rec.is_night_shift = True
            else:
                rec.is_night_shift = False

    @api.constrains('work_begins', 'work_ends', 'ot_begins', 'standard_hours')
    def _check_hours(self):
        for rec in self:
            if not (0 <= rec.work_begins < 24) or not (0 <= rec.work_ends < 24) or not (0 <= rec.ot_begins < 24):
                raise ValidationError(_("Shift hours must be between 00:00 and 23:59."))
            if rec.standard_hours <= 0:
                raise ValidationError(_("Standard working hours must be greater than 0."))

    def get_shift_datetimes(self, target_date, tz_name=None):
        """
        Given a target_date (date object or YYYY-MM-DD string),
        computes naive UTC (start_dt, end_dt) for this shift based on timezone.
        """
        self.ensure_one()
        if isinstance(target_date, str):
            target_date = fields.Date.from_string(target_date)

        tz = pytz.timezone(tz_name or self.env.user.tz or 'UTC')

        start_h = int(self.work_begins)
        start_m = int(round((self.work_begins - start_h) * 60))
        end_h = int(self.work_ends)
        end_m = int(round((self.work_ends - end_h) * 60))

        local_start = tz.localize(datetime.combine(target_date, datetime.min.time().replace(hour=start_h, minute=start_m)))
        
        # If night shift crossing midnight, end date is the next calendar day
        end_date = target_date + timedelta(days=1) if self.is_night_shift else target_date
        local_end = tz.localize(datetime.combine(end_date, datetime.min.time().replace(hour=end_h, minute=end_m)))

        utc_start = local_start.astimezone(pytz.utc).replace(tzinfo=None)
        utc_end = local_end.astimezone(pytz.utc).replace(tzinfo=None)
        return utc_start, utc_end
