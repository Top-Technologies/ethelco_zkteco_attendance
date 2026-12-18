# -*- coding: utf-8 -*-
from odoo import models, fields, api, _


class HrContractHistory(models.Model):
    _inherit = 'hr.contract.history'

    total_overtime_hours = fields.Float(
        string='Total Approved OT (Hours)',
        compute='_compute_attendance_summary',
        digits=(6, 2),
        help="Total overtime hours approved by the manager."
    )
    total_payable_ot_hours = fields.Float(
        string='Total Payable OT (Hours)',
        compute='_compute_attendance_summary',
        digits=(6, 2),
        help="Total equivalent payable overtime hours based on categorized rates (1.5x, 2.0x, 1.75x, 2.5x)."
    )
    ot_weekday_hours = fields.Float(string='Weekdays OT (Hours)', compute='_compute_attendance_summary', digits=(6, 2))
    ot_weekend_hours = fields.Float(string='Weekends OT (Hours)', compute='_compute_attendance_summary', digits=(6, 2))
    ot_night_hours = fields.Float(string='Night OT (Hours)', compute='_compute_attendance_summary', digits=(6, 2))
    ot_holiday_hours = fields.Float(string='Holiday OT (Hours)', compute='_compute_attendance_summary', digits=(6, 2))
    approved_overtime_ids = fields.Many2many(
        'zk.overtime',
        string='Approved Overtime Records',
        compute='_compute_attendance_summary'
    )

    total_absent_days = fields.Float(
        string='Total Approved Absent Days',
        compute='_compute_attendance_summary',
        digits=(4, 2),
        help="Total absent days approved by the manager."
    )
    total_absent_hours = fields.Float(
        string='Total Approved Absent Hours',
        compute='_compute_attendance_summary',
        digits=(6, 2),
        help="Total absent hours lost approved by the manager (converted at standard 8h/day)."
    )
    unexcused_absent_hours = fields.Float(string='Unexcused Absent Hours', compute='_compute_attendance_summary', digits=(6, 2))
    excused_absent_hours = fields.Float(string='Excused Absent Hours', compute='_compute_attendance_summary', digits=(6, 2))
    approved_absenteeism_ids = fields.Many2many(
        'zk.absenteeism',
        string='Approved Absenteeism Records',
        compute='_compute_attendance_summary'
    )
    settled_overtime_ids = fields.Many2many(
        'zk.overtime',
        'contract_history_settled_ot_rel',
        string='Settled Overtime History',
        compute='_compute_attendance_summary'
    )
    settled_absenteeism_ids = fields.Many2many(
        'zk.absenteeism',
        'contract_history_settled_abs_rel',
        string='Settled Absenteeism History',
        compute='_compute_attendance_summary'
    )

    # Working Basis & Rate
    monthly_working_hours = fields.Float(
        string='Monthly Working Hours',
        compute='_compute_attendance_summary',
        digits=(6, 2),
        help="Standard monthly working hours used as basis for hourly wage calculation (default 176.0 = 22 days * 8 hours)."
    )
    base_hourly_rate = fields.Float(
        string='Base Hourly Rate',
        compute='_compute_attendance_summary',
        digits=(16, 2),
        help="Base hourly rate calculated as Monthly Wage divided by Monthly Working Hours."
    )
    total_overtime_payment = fields.Float(
        string='Total Overtime Payment',
        compute='_compute_attendance_summary',
        digits=(16, 2),
        help="Calculated monetary payment for approved overtime (Total Payable OT Hours * Base Hourly Rate)."
    )
    total_absent_deduction = fields.Float(
        string='Total Absent Deduction',
        compute='_compute_attendance_summary',
        digits=(16, 2),
        help="Calculated monetary deduction for absent hours (Unexcused Absent Hours * Base Hourly Rate)."
    )

    def _compute_attendance_summary(self):
        Overtime = self.env['zk.overtime']
        Absenteeism = self.env['zk.absenteeism']
        for rec in self:
            emp = rec.employee_id
            if not emp:
                rec.total_overtime_hours = 0.0
                rec.total_payable_ot_hours = 0.0
                rec.ot_weekday_hours = 0.0
                rec.ot_weekend_hours = 0.0
                rec.ot_night_hours = 0.0
                rec.ot_holiday_hours = 0.0
                rec.approved_overtime_ids = False
                rec.settled_overtime_ids = False
                rec.total_absent_days = 0.0
                rec.total_absent_hours = 0.0
                rec.unexcused_absent_hours = 0.0
                rec.excused_absent_hours = 0.0
                rec.approved_absenteeism_ids = False
                rec.settled_absenteeism_ids = False
                rec.monthly_working_hours = 176.0
                rec.base_hourly_rate = 0.0
                rec.total_overtime_payment = 0.0
                rec.total_absent_deduction = 0.0
                continue

            # Overtime approved by manager AND not yet settled/paid in payroll
            ot_recs = Overtime.search([
                ('employee_id', '=', emp.id),
                ('is_paid', '=', False),
                '|',
                ('state', 'in', ('to_approve_hr', 'approved')),
                ('manager_approved_by', '!=', False)
            ])
            rec.approved_overtime_ids = ot_recs
            rec.settled_overtime_ids = Overtime.search([
                ('employee_id', '=', emp.id),
                ('is_paid', '=', True)
            ])
            rec.total_overtime_hours = sum(ot_recs.mapped('overtime_hours'))
            rec.total_payable_ot_hours = sum(ot_recs.mapped('payable_hours'))
            rec.ot_weekday_hours = sum(ot_recs.filtered(lambda r: r.overtime_type == 'weekday').mapped('overtime_hours'))
            rec.ot_weekend_hours = sum(ot_recs.filtered(lambda r: r.overtime_type == 'weekend').mapped('overtime_hours'))
            rec.ot_night_hours = sum(ot_recs.filtered(lambda r: r.overtime_type == 'night').mapped('overtime_hours'))
            rec.ot_holiday_hours = sum(ot_recs.filtered(lambda r: r.overtime_type == 'holiday').mapped('overtime_hours'))

            # Absenteeism approved by manager AND not yet settled/paid in payroll
            abs_recs = Absenteeism.search([
                ('employee_id', '=', emp.id),
                ('is_paid', '=', False),
                '|',
                ('state', 'in', ('approved', 'excused')),
                ('manager_approved_by', '!=', False)
            ])
            rec.approved_absenteeism_ids = abs_recs
            rec.settled_absenteeism_ids = Absenteeism.search([
                ('employee_id', '=', emp.id),
                ('is_paid', '=', True)
            ])
            rec.total_absent_days = sum(abs_recs.mapped('absent_days'))
            rec.total_absent_hours = sum(abs_recs.mapped('working_hours_lost'))
            rec.unexcused_absent_hours = sum(abs_recs.filtered(lambda r: r.state == 'approved').mapped('working_hours_lost'))
            rec.excused_absent_hours = sum(abs_recs.filtered(lambda r: r.state == 'excused').mapped('working_hours_lost'))

            mwh = (rec.contract_id.monthly_working_hours if rec.contract_id else 176.0) or 176.0
            rec.monthly_working_hours = mwh
            wage = rec.wage or (rec.contract_id.wage if rec.contract_id else 0.0) or 0.0
            rate = round(wage / mwh, 2) if mwh > 0 else 0.0
            rec.base_hourly_rate = rate
            rec.total_overtime_payment = round(rec.total_payable_ot_hours * rate, 2)
            abs_hrs = rec.unexcused_absent_hours if rec.unexcused_absent_hours > 0 else rec.total_absent_hours
            rec.total_absent_deduction = round(abs_hrs * rate, 2)


class HrContract(models.Model):
    _inherit = 'hr.contract'

    total_overtime_hours = fields.Float(
        string='Total Approved OT (Hours)',
        compute='_compute_attendance_summary',
        digits=(6, 2),
        help="Total overtime hours approved by the manager."
    )
    total_payable_ot_hours = fields.Float(
        string='Total Payable OT (Hours)',
        compute='_compute_attendance_summary',
        digits=(6, 2),
        help="Total equivalent payable overtime hours based on categorized rates (1.5x, 2.0x, 1.75x, 2.5x)."
    )
    ot_weekday_hours = fields.Float(string='Weekdays OT (Hours)', compute='_compute_attendance_summary', digits=(6, 2))
    ot_weekend_hours = fields.Float(string='Weekends OT (Hours)', compute='_compute_attendance_summary', digits=(6, 2))
    ot_night_hours = fields.Float(string='Night OT (Hours)', compute='_compute_attendance_summary', digits=(6, 2))
    ot_holiday_hours = fields.Float(string='Holiday OT (Hours)', compute='_compute_attendance_summary', digits=(6, 2))
    approved_overtime_ids = fields.Many2many(
        'zk.overtime',
        string='Approved Overtime Records',
        compute='_compute_attendance_summary'
    )

    total_absent_days = fields.Float(
        string='Total Approved Absent Days',
        compute='_compute_attendance_summary',
        digits=(4, 2),
        help="Total absent days approved by the manager."
    )
    total_absent_hours = fields.Float(
        string='Total Approved Absent Hours',
        compute='_compute_attendance_summary',
        digits=(6, 2),
        help="Total absent hours lost approved by the manager (converted at standard 8h/day)."
    )
    unexcused_absent_hours = fields.Float(string='Unexcused Absent Hours', compute='_compute_attendance_summary', digits=(6, 2))
    excused_absent_hours = fields.Float(string='Excused Absent Hours', compute='_compute_attendance_summary', digits=(6, 2))
    approved_absenteeism_ids = fields.Many2many(
        'zk.absenteeism',
        string='Approved Absenteeism Records',
        compute='_compute_attendance_summary'
    )
    settled_overtime_ids = fields.Many2many(
        'zk.overtime',
        'contract_settled_ot_rel',
        string='Settled Overtime History',
        compute='_compute_attendance_summary'
    )
    settled_absenteeism_ids = fields.Many2many(
        'zk.absenteeism',
        'contract_settled_abs_rel',
        string='Settled Absenteeism History',
        compute='_compute_attendance_summary'
    )

    # Working Basis & Rate
    monthly_working_hours = fields.Float(
        string='Monthly Working Hours',
        default=176.0,
        digits=(6, 2),
        help="Standard monthly working hours used as basis for hourly wage calculation (default 176.0 = 22 days * 8 hours)."
    )
    base_hourly_rate = fields.Float(
        string='Base Hourly Rate',
        compute='_compute_attendance_summary',
        digits=(16, 2),
        help="Base hourly rate calculated as Monthly Wage divided by Monthly Working Hours."
    )
    total_overtime_payment = fields.Float(
        string='Total Overtime Payment',
        compute='_compute_attendance_summary',
        digits=(16, 2),
        help="Calculated monetary payment for approved overtime (Total Payable OT Hours * Base Hourly Rate)."
    )
    total_absent_deduction = fields.Float(
        string='Total Absent Deduction',
        compute='_compute_attendance_summary',
        digits=(16, 2),
        help="Calculated monetary deduction for absent hours (Unexcused Absent Hours * Base Hourly Rate)."
    )

    def _compute_attendance_summary(self):
        Overtime = self.env['zk.overtime']
        Absenteeism = self.env['zk.absenteeism']
        for rec in self:
            emp = rec.employee_id
            if not emp:
                rec.total_overtime_hours = 0.0
                rec.total_payable_ot_hours = 0.0
                rec.ot_weekday_hours = 0.0
                rec.ot_weekend_hours = 0.0
                rec.ot_night_hours = 0.0
                rec.ot_holiday_hours = 0.0
                rec.approved_overtime_ids = False
                rec.settled_overtime_ids = False
                rec.total_absent_days = 0.0
                rec.total_absent_hours = 0.0
                rec.unexcused_absent_hours = 0.0
                rec.excused_absent_hours = 0.0
                rec.approved_absenteeism_ids = False
                rec.settled_absenteeism_ids = False
                rec.base_hourly_rate = 0.0
                rec.total_overtime_payment = 0.0
                rec.total_absent_deduction = 0.0
                continue

            domain_ot = [
                ('employee_id', '=', emp.id),
                ('is_paid', '=', False),
                '|',
                ('state', 'in', ('to_approve_hr', 'approved')),
                ('manager_approved_by', '!=', False)
            ]
            if rec.date_start:
                domain_ot.append(('date', '>=', rec.date_start))
            if rec.date_end:
                domain_ot.append(('date', '<=', rec.date_end))

            ot_recs = Overtime.search(domain_ot)
            rec.approved_overtime_ids = ot_recs
            rec.settled_overtime_ids = Overtime.search([
                ('employee_id', '=', emp.id),
                ('is_paid', '=', True)
            ])
            rec.total_overtime_hours = sum(ot_recs.mapped('overtime_hours'))
            rec.total_payable_ot_hours = sum(ot_recs.mapped('payable_hours'))
            rec.ot_weekday_hours = sum(ot_recs.filtered(lambda r: r.overtime_type == 'weekday').mapped('overtime_hours'))
            rec.ot_weekend_hours = sum(ot_recs.filtered(lambda r: r.overtime_type == 'weekend').mapped('overtime_hours'))
            rec.ot_night_hours = sum(ot_recs.filtered(lambda r: r.overtime_type == 'night').mapped('overtime_hours'))
            rec.ot_holiday_hours = sum(ot_recs.filtered(lambda r: r.overtime_type == 'holiday').mapped('overtime_hours'))

            domain_abs = [
                ('employee_id', '=', emp.id),
                ('is_paid', '=', False),
                '|',
                ('state', 'in', ('approved', 'excused')),
                ('manager_approved_by', '!=', False)
            ]
            if rec.date_start:
                domain_abs.append(('date', '>=', rec.date_start))
            if rec.date_end:
                domain_abs.append(('date', '<=', rec.date_end))

            abs_recs = Absenteeism.search(domain_abs)
            rec.approved_absenteeism_ids = abs_recs
            rec.settled_absenteeism_ids = Absenteeism.search([
                ('employee_id', '=', emp.id),
                ('is_paid', '=', True)
            ])
            rec.total_absent_days = sum(abs_recs.mapped('absent_days'))
            rec.total_absent_hours = sum(abs_recs.mapped('working_hours_lost'))
            rec.unexcused_absent_hours = sum(abs_recs.filtered(lambda r: r.state == 'approved').mapped('working_hours_lost'))
            rec.excused_absent_hours = sum(abs_recs.filtered(lambda r: r.state == 'excused').mapped('working_hours_lost'))

            mwh = rec.monthly_working_hours or 176.0
            wage = rec.wage or 0.0
            rate = round(wage / mwh, 2) if mwh > 0 else 0.0
            rec.base_hourly_rate = rate
            rec.total_overtime_payment = round(rec.total_payable_ot_hours * rate, 2)
            abs_hrs = rec.unexcused_absent_hours if rec.unexcused_absent_hours > 0 else rec.total_absent_hours
            rec.total_absent_deduction = round(abs_hrs * rate, 2)
