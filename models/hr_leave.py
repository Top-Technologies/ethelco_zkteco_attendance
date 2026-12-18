# -*- coding: utf-8 -*-
import logging
from datetime import datetime
from odoo import models, fields, api, _

_logger = logging.getLogger(__name__)


class HrLeave(models.Model):
    _inherit = 'hr.leave'

    def action_validate(self):
        res = super(HrLeave, self).action_validate()
        self._sync_attendance_on_leave()
        return res

    def action_refuse(self):
        res = super(HrLeave, self).action_refuse()
        self._revert_attendance_on_leave()
        return res

    def unlink(self):
        self._revert_attendance_on_leave()
        return super(HrLeave, self).unlink()

    def write(self, vals):
        res = super(HrLeave, self).write(vals)
        if vals.get('state') == 'validate':
            self._sync_attendance_on_leave()
        elif vals.get('state') in ('confirm', 'refuse', 'draft'):
            self._revert_attendance_on_leave()
        return res

    def _sync_attendance_on_leave(self):
        """
        When a time off / leave is approved (Annual Leave, Sick Time Off, etc.),
        synchronize employee attendance status to 'on_leave' and mention the configured leave type.
        Also convert any unexcused absenteeism records on those days to 'leave' (0 lost hours).
        """
        Attendance = self.env['hr.attendance']
        Absenteeism = self.env['zk.absenteeism']

        for leave in self.filtered(lambda l: l.state == 'validate' and l.employee_id):
            emp = leave.employee_id
            date_from = leave.date_from
            date_to = leave.date_to
            leave_name = leave.holiday_status_id.name or _("Time Off")

            # 1. Update any existing attendances in this date range
            attendances = Attendance.search([
                ('employee_id', '=', emp.id),
                ('check_in', '<=', date_to),
                ('check_in', '>=', date_from),
            ])
            for att in attendances:
                att.write({
                    'attendance_status': 'on_leave',
                    'leave_id': leave.id,
                    'leave_type_id': leave.holiday_status_id.id,
                    'leave_type_name': leave_name,
                })

            # 2. Update any existing absenteeism records in this date range
            start_date = date_from.date()
            end_date = date_to.date()
            abs_recs = Absenteeism.search([
                ('employee_id', '=', emp.id),
                ('date', '>=', start_date),
                ('date', '<=', end_date),
                ('state', '!=', 'paid'),
            ])
            for ab in abs_recs:
                ab.write({
                    'state': 'leave',
                    'working_hours_lost': 0.0,
                    'absent_days': 0.0,
                    'reason': _("Approved Time Off: %s") % leave_name,
                })

    def _revert_attendance_on_leave(self):
        """Revert attendances linked to this leave when cancelled, refused, or unlinked."""
        Attendance = self.env['hr.attendance']
        for leave in self:
            attendances = Attendance.search([('leave_id', '=', leave.id)])
            for att in attendances:
                att.write({
                    'leave_id': False,
                    'leave_type_id': False,
                    'leave_type_name': False,
                })
                att._compute_attendance_status()
