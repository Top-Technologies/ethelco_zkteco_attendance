# -*- coding: utf-8 -*-
import logging
from odoo import models, fields, api, _

_logger = logging.getLogger(__name__)


class HrPayslip(models.Model):
    _inherit = 'hr.payslip'

    attendance_settled = fields.Boolean(
        string='Attendance & OT Settled',
        default=False,
        readonly=True,
        copy=False,
        help="Flag indicating that attendance overtime and absenteeism records were settled in payroll and contract counters returned to 0."
    )
    overtime_ids = fields.One2many(
        'zk.overtime',
        'payslip_id',
        string='Settled Overtime Records'
    )
    absenteeism_ids = fields.One2many(
        'zk.absenteeism',
        'payslip_id',
        string='Settled Absenteeism Records'
    )

    # Computed figures for the payslip (shows pending before payment, and settled after payment)
    attendance_hourly_rate = fields.Float(
        string='Hourly Rate Applied',
        compute='_compute_attendance_figures',
        digits=(16, 2),
        help="Base hourly rate applied for overtime payment and absence deductions."
    )
    attendance_overtime_hours = fields.Float(
        string='Total Overtime Hours',
        compute='_compute_attendance_figures',
        digits=(6, 2),
        help="Total approved overtime hours eligible/settled in this payslip."
    )
    attendance_payable_ot_hours = fields.Float(
        string='Total Payable OT Hours',
        compute='_compute_attendance_figures',
        digits=(6, 2),
        help="Total payable equivalent overtime hours with multipliers applied."
    )
    attendance_overtime_amount = fields.Float(
        string='Total Overtime Payment',
        compute='_compute_attendance_figures',
        digits=(16, 2),
        help="Total monetary overtime payment calculated for this payslip."
    )
    attendance_absent_days = fields.Float(
        string='Total Absent Days',
        compute='_compute_attendance_figures',
        digits=(4, 2),
        help="Total approved absent days eligible/settled in this payslip."
    )
    attendance_absent_hours = fields.Float(
        string='Total Absent Hours',
        compute='_compute_attendance_figures',
        digits=(6, 2),
        help="Total absent hours eligible/settled in this payslip."
    )
    attendance_unexcused_absent_hours = fields.Float(
        string='Unexcused Absent Hours',
        compute='_compute_attendance_figures',
        digits=(6, 2),
        help="Total unexcused absent hours subject to salary deduction."
    )
    attendance_absent_deduction = fields.Float(
        string='Total Absent Deduction',
        compute='_compute_attendance_figures',
        digits=(16, 2),
        help="Total monetary absence deduction calculated for this payslip."
    )

    def _get_eligible_attendance_records(self):
        """
        Find approved attendance records eligible for settlement in this payslip:
        Either already linked to this payslip (if settled), or unpaid approved records
        for this employee up to payslip.date_to.
        """
        self.ensure_one()
        emp = self.employee_id
        if not emp:
            return self.env['zk.overtime'], self.env['zk.absenteeism']

        if self.attendance_settled:
            return self.overtime_ids, self.absenteeism_ids

        Overtime = self.env['zk.overtime']
        Absenteeism = self.env['zk.absenteeism']

        ot_domain = [
            ('employee_id', '=', emp.id),
            ('is_paid', '=', False),
            '|',
            ('state', 'in', ('to_approve_hr', 'approved')),
            ('manager_approved_by', '!=', False)
        ]
        abs_domain = [
            ('employee_id', '=', emp.id),
            ('is_paid', '=', False),
            '|',
            ('state', 'in', ('approved', 'excused')),
            ('manager_approved_by', '!=', False)
        ]

        if self.date_to:
            ot_domain.append(('date', '<=', self.date_to))
            abs_domain.append(('date', '<=', self.date_to))

        ot_recs = Overtime.search(ot_domain)
        abs_recs = Absenteeism.search(abs_domain)
        return ot_recs, abs_recs

    @api.depends('employee_id', 'contract_id', 'date_to', 'attendance_settled', 'overtime_ids', 'absenteeism_ids')
    def _compute_attendance_figures(self):
        for slip in self:
            contract = slip.contract_id or (slip.employee_id.contract_id if slip.employee_id else False)
            mwh = (contract.monthly_working_hours if contract else 176.0) or 176.0
            wage = (contract.wage if contract else 0.0) or 0.0
            hourly_rate = round(wage / mwh, 2) if mwh > 0 else 0.0
            slip.attendance_hourly_rate = hourly_rate

            ot_recs, abs_recs = slip._get_eligible_attendance_records()

            ot_hrs = sum(ot_recs.mapped('overtime_hours'))
            payable_hrs = sum(ot_recs.mapped('payable_hours'))
            slip.attendance_overtime_hours = ot_hrs
            slip.attendance_payable_ot_hours = payable_hrs
            slip.attendance_overtime_amount = round(payable_hrs * hourly_rate, 2)

            abs_days = sum(abs_recs.mapped('absent_days'))
            abs_hrs = sum(abs_recs.mapped('working_hours_lost'))
            unexcused_hrs = sum(abs_recs.filtered(lambda r: r.state in ('approved', 'paid') or not r.state == 'excused').mapped('working_hours_lost'))
            slip.attendance_absent_days = abs_days
            slip.attendance_absent_hours = abs_hrs
            slip.attendance_unexcused_absent_hours = unexcused_hrs
            slip.attendance_absent_deduction = round(unexcused_hrs * hourly_rate, 2)

    def _settle_attendance_records(self):
        """
        Mark eligible overtime and absenteeism records as paid and linked to this payslip.
        This immediately resets contract approved OT and absent hours back to 0.
        """
        for slip in self:
            if slip.attendance_settled:
                continue
            ot_recs, abs_recs = slip._get_eligible_attendance_records()
            pay_date = slip.date_to or fields.Date.context_today(slip)

            for ot in ot_recs.sudo():
                ot.write({
                    'previous_state': ot.state,
                    'is_paid': True,
                    'state': 'paid',
                    'payslip_id': slip.id,
                    'paid_date': pay_date,
                })

            for ab in abs_recs.sudo():
                ab.write({
                    'previous_state': ab.state,
                    'is_paid': True,
                    'state': 'paid',
                    'payslip_id': slip.id,
                    'paid_date': pay_date,
                })

            slip.write({'attendance_settled': True})
            _logger.info(
                "Settled %s OT records and %s Absenteeism records for employee %s on Payslip %s (Payment Date: %s)",
                len(ot_recs), len(abs_recs), slip.employee_id.name, slip.name, pay_date
            )

    def _reset_settled_attendance_records(self):
        """
        Revert settled records back to approved / unpaid when payslip is reset or cancelled.
        """
        for slip in self:
            if not slip.attendance_settled and not slip.overtime_ids and not slip.absenteeism_ids:
                continue
            for ot in slip.overtime_ids.sudo():
                ot.write({
                    'state': ot.previous_state or 'approved',
                    'is_paid': False,
                    'payslip_id': False,
                    'paid_date': False,
                })
            for ab in slip.absenteeism_ids.sudo():
                ab.write({
                    'state': ab.previous_state or 'approved',
                    'is_paid': False,
                    'payslip_id': False,
                    'paid_date': False,
                })
            slip.write({'attendance_settled': False})
            _logger.info(
                "Reset attendance settlement for employee %s on Payslip %s",
                slip.employee_id.name, slip.name
            )

    def action_payslip_paid(self):
        """Triggered when salary payment is marked as paid on payroll."""
        res = super(HrPayslip, self).action_payslip_paid()
        self._settle_attendance_records()
        return res

    def action_payslip_cancel(self):
        """Reset settlement when payslip is cancelled."""
        self._reset_settled_attendance_records()
        return super(HrPayslip, self).action_payslip_cancel()

    def action_payslip_draft(self):
        """Reset settlement when payslip is set back to draft."""
        self._reset_settled_attendance_records()
        return super(HrPayslip, self).action_payslip_draft()

    def write(self, vals):
        res = super(HrPayslip, self).write(vals)
        if vals.get('state') == 'paid':
            self._settle_attendance_records()
        elif vals.get('state') in ('draft', 'cancel'):
            self._reset_settled_attendance_records()
        return res

    def action_settle_attendance(self):
        """Manual action button to settle attendance and reset contract to 0."""
        self._settle_attendance_records()
        return True

    def action_reset_settle_attendance(self):
        """Manual action button to reopen/reset settled attendance."""
        self._reset_settled_attendance_records()
        return True
