# -*- coding: utf-8 -*-
from odoo import models, fields


class ResCompany(models.Model):
    _inherit = 'res.company'

    zk_working_days_per_month = fields.Integer(
        string='Working Days per Month',
        default=26,
        help="Basis for salary deduction and hourly rate calculations (default: 26 days)."
    )
    zk_working_hours_per_day = fields.Float(
        string='Working Hours per Day',
        default=8.0,
        help="Basis for hourly/minute rate calculations (default: 8 hours)."
    )
    zk_ot_rate_weekday = fields.Float(
        string='Weekday Overtime Rate Multiplier',
        default=1.5,
        digits=(4, 2),
        help="Finance multiplier for approved regular weekday overtime (e.g. 1.5x)."
    )
    zk_ot_rate_night = fields.Float(
        string='Night Overtime Rate Multiplier',
        default=1.75,
        digits=(4, 2),
        help="Finance multiplier for approved night overtime."
    )
    zk_ot_rate_weekend = fields.Float(
        string='Weekend / Rest Day Overtime Multiplier',
        default=2.0,
        digits=(4, 2),
        help="Finance multiplier for approved weekend or scheduled rest day overtime."
    )
    zk_ot_rate_holiday = fields.Float(
        string='Public Holiday Overtime Multiplier',
        default=2.5,
        digits=(4, 2),
        help="Finance multiplier for approved public holiday work when paid instead of replacement rest."
    )
    zk_holiday_payment_rule = fields.Selection([
        ('rest_day', 'Replacement Rest Day (No Extra Pay)'),
        ('paid_multiplier', 'Paid with Holiday Multiplier'),
        ('choice', 'Management Choice (Rest Day or Paid)'),
    ], string='Public Holiday Payment Rule', default='choice',
       help="Default Finance rule for Retail staff working on Ethiopian public holidays.")
    zk_payroll_cutoff_start_day = fields.Integer(
        string='Payroll Period Start Day',
        default=29,
        help="Day of the previous month when the payroll period starts (default: 29)."
    )
    zk_payroll_cutoff_end_day = fields.Integer(
        string='Payroll Period End Day',
        default=28,
        help="Day of the current month when the payroll period ends (default: 28)."
    )


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    zk_working_days_per_month = fields.Integer(
        related='company_id.zk_working_days_per_month', readonly=False)
    zk_working_hours_per_day = fields.Float(
        related='company_id.zk_working_hours_per_day', readonly=False)
    zk_ot_rate_weekday = fields.Float(
        related='company_id.zk_ot_rate_weekday', readonly=False)
    zk_ot_rate_night = fields.Float(
        related='company_id.zk_ot_rate_night', readonly=False)
    zk_ot_rate_weekend = fields.Float(
        related='company_id.zk_ot_rate_weekend', readonly=False)
    zk_ot_rate_holiday = fields.Float(
        related='company_id.zk_ot_rate_holiday', readonly=False)
    zk_holiday_payment_rule = fields.Selection(
        related='company_id.zk_holiday_payment_rule', readonly=False)
    zk_payroll_cutoff_start_day = fields.Integer(
        related='company_id.zk_payroll_cutoff_start_day', readonly=False)
    zk_payroll_cutoff_end_day = fields.Integer(
        related='company_id.zk_payroll_cutoff_end_day', readonly=False)
