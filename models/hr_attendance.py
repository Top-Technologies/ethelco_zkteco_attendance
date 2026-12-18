# -*- coding: utf-8 -*-
from datetime import datetime, timedelta
import pytz
from odoo import models, fields, api, _
from odoo.exceptions import ValidationError


class HrAttendance(models.Model):
    _inherit = 'hr.attendance'

    attendance_status = fields.Selection([
        ('present', 'Present'),
        ('missing_punch', 'Missing Punch'),
        ('absent', 'Absent'),
        ('on_leave', 'On Leave'),
    ], string='Status', compute='_compute_attendance_status', store=True, readonly=False, index=True)

    leave_id = fields.Many2one(
        'hr.leave',
        string='Time Off / Leave',
        compute='_compute_attendance_status',
        store=True,
        readonly=True,
        index=True,
        help="Linked approved time off / leave record."
    )
    leave_type_id = fields.Many2one(
        'hr.leave.type',
        string='Leave Type',
        compute='_compute_attendance_status',
        store=True,
        readonly=True,
        help="Configured time off type (e.g. Annual Leave, Sick Time Off, etc.)."
    )
    leave_type_name = fields.Char(
        string='Time Off Type',
        compute='_compute_attendance_status',
        store=True,
        readonly=True,
        help="Displays the specific configured time off type (e.g. Annual Leave, Sick Time Off, Compensatory Days)."
    )

    @api.depends('check_in', 'check_out', 'punch_source', 'worked_hours', 'employee_id')
    def _compute_attendance_status(self):
        Leave = self.env['hr.leave']
        for att in self:
            emp = att.employee_id
            target_date = False
            if att.check_in:
                tz_name = emp.tz or emp.user_id.tz or self.env.user.tz or 'UTC'
                try:
                    tz = pytz.timezone(tz_name)
                    target_date = pytz.utc.localize(att.check_in).astimezone(tz).date()
                except Exception:
                    target_date = att.check_in.date()
            elif att.check_out:
                target_date = att.check_out.date()

            # 1. CHECK FOR APPROVED TIME OFF / LEAVE FIRST
            leave = False
            if emp and target_date and 'hr.leave' in self.env:
                day_start = datetime.combine(target_date, datetime.min.time())
                day_end = datetime.combine(target_date, datetime.max.time())
                leave = Leave.search([
                    ('employee_id', '=', emp.id),
                    ('state', 'in', ('validate', 'validate1')),
                    ('date_from', '<=', day_end),
                    ('date_to', '>=', day_start),
                ], limit=1)

            if leave:
                # The employee is on approved leave: status MUST be 'on_leave'
                # Not absent, not present, not missing punch - it should just say on leave!
                att.attendance_status = 'on_leave'
                att.leave_id = leave.id
                att.leave_type_id = leave.holiday_status_id.id
                att.leave_type_name = leave.holiday_status_id.name
                continue

            att.leave_id = False
            att.leave_type_id = False
            att.leave_type_name = False

            if att.punch_source == 'absent':
                att.attendance_status = 'absent'
            elif att.check_in and not att.check_out:
                # Only one punch recorded: Missing Punch!
                att.attendance_status = 'missing_punch'
            elif att.check_in and att.check_out:
                # Two punches: check-in and check-out
                if att.check_in == att.check_out and att.worked_hours == 0 and att.punch_source == 'absent':
                    att.attendance_status = 'absent'
                elif att.check_in == att.check_out and att.worked_hours == 0:
                    att.attendance_status = 'missing_punch'
                else:
                    # Valid two punches: Present!
                    att.attendance_status = 'present'
            else:
                att.attendance_status = 'missing_punch'

    punch_source = fields.Selection([
        ('manual', 'Manual Entry'),
        ('kiosk', 'Odoo Kiosk'),
        ('biometric', 'ZKTeco Biometric Device'),
        ('absent', 'Absent / No Punch'),
        ('leave', 'Time Off / Leave')
    ], string='Punch Source', default='manual', readonly=True, index=True)

    check_in_device_id = fields.Many2one('zk.device', string='Check-In Device', readonly=True)
    lunch_out = fields.Datetime(string='Lunch Out')
    lunch_in = fields.Datetime(string='Lunch In')
    lunch_out_device_id = fields.Many2one('zk.device', string='Lunch-Out Device', readonly=True)
    lunch_in_device_id = fields.Many2one('zk.device', string='Lunch-In Device', readonly=True)
    check_out_device_id = fields.Many2one('zk.device', string='Check-Out Device', readonly=True)
    check_in_log_id = fields.Many2one('zk.attendance.log', string='Check-In Raw Log', readonly=True)
    lunch_out_log_id = fields.Many2one('zk.attendance.log', string='Lunch-Out Raw Log', readonly=True)
    lunch_in_log_id = fields.Many2one('zk.attendance.log', string='Lunch-In Raw Log', readonly=True)
    check_out_log_id = fields.Many2one('zk.attendance.log', string='Check-Out Raw Log', readonly=True)

    # 4-punch delay / early departure metrics
    lunch_delay_minutes = fields.Integer(string='Lunch Delay (Minutes)', default=0)
    early_departure_minutes = fields.Integer(string='Early Departure (Minutes)', default=0)

    # HR Exception & Correction Audit Trail
    hr_exception_state = fields.Selection([
        ('none', 'No Exception'),
        ('pending_hr', 'Pending HR Review'),
        ('corrected', 'Corrected by HR'),
    ], string='Exception Status', default='none', index=True)
    original_check_in = fields.Datetime(string='Original Check-In', readonly=True)
    original_lunch_out = fields.Datetime(string='Original Lunch-Out', readonly=True)
    original_lunch_in = fields.Datetime(string='Original Lunch-In', readonly=True)
    original_check_out = fields.Datetime(string='Original Check-Out', readonly=True)
    correction_reason = fields.Text(string='HR Correction Reason')
    corrected_by_id = fields.Many2one('res.users', string='Corrected By', readonly=True)
    correction_date = fields.Datetime(string='Correction Date', readonly=True)

    # Shift & Rotation Links (Only populated if employee works on shifts)
    shift_id = fields.Many2one('zk.shift', string='Assigned Shift', index=True)
    is_night_shift = fields.Boolean(string='Night Shift', related='shift_id.is_night_shift', store=True, readonly=True)
    shift_group_id = fields.Many2one('zk.shift.group', string='Shift Group', related='employee_id.shift_group_id', store=True, readonly=True)
    late_minutes = fields.Integer(
        string='Late (Minutes)',
        compute='_compute_late_minutes',
        store=True,
        readonly=True,
        help="Minutes employee arrived after scheduled shift or work policy start time."
    )
    overtime_hours = fields.Float(string='Calculated OT (Hours)', compute='_compute_overtime_hours', store=True, readonly=True)

    @api.constrains('check_in', 'check_out', 'employee_id')
    def _check_validity(self):
        """
        Allow Attendance Administrators and Managers to manually edit and correct
        attendance records without being blocked by strict Odoo overlap validation.
        Also allow Absent attendance records (check_in == check_out) to exist safely.
        """
        for attendance in self:
            if attendance.attendance_status in ('absent', 'on_leave'):
                # Absent and On Leave placeholder records don't trigger overlap errors
                continue
            if attendance.check_out and attendance.check_out < attendance.check_in:
                raise ValidationError(_("Check-out time must be after check-in time!"))

        is_admin = (
            self.env.user.has_group('hr_attendance.group_hr_attendance_manager')
            or self.env.user.has_group('hr_attendance.group_hr_attendance_officer')
            or self.env.user.has_group('ethelco_zkteco_attendance.group_zkteco_manager')
            or self.env.user.has_group('ethelco_zkteco_attendance.group_zkteco_user')
            or self.env.user.has_group('base.group_system')
            or self.env.user.has_group('base.group_erp_manager')
            or self.env.is_superuser()
            or self.env.user.id == 1
        )
        if is_admin:
            return

        # For non-admin users, enforce standard Odoo validity checks for non-absent/leave records
        non_absent = self.filtered(lambda a: a.attendance_status not in ('absent', 'on_leave'))
        if non_absent:
            return super(HrAttendance, non_absent)._check_validity()

    @api.depends('worked_hours', 'employee_id', 'shift_id', 'attendance_status')
    def _compute_overtime_hours(self):
        """Calculate overtime based on assigned shift or regular work policy."""
        for att in self:
            if att.attendance_status in ('absent', 'on_leave', 'missing_punch'):
                att.overtime_hours = 0.0
                continue
            if att.worked_hours and att.employee_id:
                emp = att.employee_id
                shift = att.shift_id or (emp.get_shift_for_date(att.check_in.date()) if (emp.has_shift and att.check_in) else False)
                policy = emp.work_policy_id

                if shift:
                    standard_hours = shift.standard_hours or 8.0
                elif policy:
                    standard_hours = policy.standard_hours or 8.0
                else:
                    standard_hours = emp.resource_calendar_id.hours_per_day or 8.0

                if att.worked_hours > standard_hours:
                    att.overtime_hours = round(att.worked_hours - standard_hours, 2)
                else:
                    att.overtime_hours = 0.0
            else:
                att.overtime_hours = 0.0

    @api.depends('check_in', 'shift_id', 'employee_id', 'attendance_status')
    def _compute_late_minutes(self):
        """Compute late minutes based on assigned shift or employee regular work policy."""
        for att in self:
            if not att.check_in or att.attendance_status in ('absent', 'on_leave'):
                att.late_minutes = 0
                continue

            emp = att.employee_id
            if not emp:
                att.late_minutes = 0
                continue

            tz_name = (
                emp.tz if emp.tz and emp.tz != 'UTC'
                else (emp.user_id.tz if emp.user_id and emp.user_id.tz
                      else (self.env.user.tz or 'Africa/Addis_Ababa'))
            )
            try:
                tz = pytz.timezone(tz_name)
            except Exception:
                tz = pytz.timezone('UTC')

            local_checkin = pytz.utc.localize(att.check_in).astimezone(tz)
            target_date = local_checkin.date()

            shift = att.shift_id or (emp.get_shift_for_date(target_date) if emp.has_shift else False)
            policy = emp.work_policy_id

            if shift:
                if shift.is_night_shift and local_checkin.hour < shift.work_ends:
                    target_date = target_date - timedelta(days=1)
                utc_start, _ = shift.get_shift_datetimes(target_date, tz_name)
            else:
                work_begins = policy.work_begins if policy else 8.0
                start_h = int(work_begins)
                start_m = int(round((work_begins - start_h) * 60))
                local_start = tz.localize(datetime.combine(target_date, datetime.min.time().replace(hour=start_h, minute=start_m)))
                utc_start = local_start.astimezone(pytz.utc).replace(tzinfo=None)

            if att.check_in > utc_start:
                diff_sec = (att.check_in - utc_start).total_seconds()
                att.late_minutes = int(diff_sec // 60)
            else:
                att.late_minutes = 0

    def write(self, vals):
        punch_fields = ('check_in', 'lunch_out', 'lunch_in', 'check_out')
        if any(f in vals for f in punch_fields) and not self.env.context.get('skip_hr_audit'):
            for att in self:
                if 'check_in' in vals and not att.original_check_in and att.check_in:
                    vals.setdefault('original_check_in', att.check_in)
                if 'lunch_out' in vals and not att.original_lunch_out and att.lunch_out:
                    vals.setdefault('original_lunch_out', att.lunch_out)
                if 'lunch_in' in vals and not att.original_lunch_in and att.lunch_in:
                    vals.setdefault('original_lunch_in', att.lunch_in)
                if 'check_out' in vals and not att.original_check_out and att.check_out:
                    vals.setdefault('original_check_out', att.check_out)
                if att.punch_source == 'biometric':
                    vals.setdefault('hr_exception_state', 'corrected')
                    vals.setdefault('corrected_by_id', self.env.user.id)
                    vals.setdefault('correction_date', fields.Datetime.now())
        res = super(HrAttendance, self).write(vals)
        if 'check_in' in vals or 'check_out' in vals or 'worked_hours' in vals:
            # Sync with linked overtime record or generate one immediately
            Overtime = self.env['zk.overtime']
            for att in self:
                if not att.check_in or not att.check_out or att.attendance_status in ('absent', 'on_leave'):
                    continue
                ot_rec = Overtime.search([('attendance_id', '=', att.id)], limit=1)
                shift = att.shift_id or (att.employee_id.get_shift_for_date(att.check_in.date()) if att.employee_id.has_shift else False)
                policy = att.employee_id.work_policy_id
                std_hours = shift.standard_hours if shift else (policy.standard_hours if policy else 8.0)
                if att.worked_hours > std_hours:
                    ot_hours = round(att.worked_hours - std_hours, 2)
                    if ot_rec:
                        if ot_rec.state in ('draft', 'to_approve_manager'):
                            ot_rec.write({
                                'actual_hours': att.worked_hours,
                                'overtime_hours': ot_hours,
                            })
                    else:
                        Overtime.action_generate_daily_overtime(att.check_in.date())
                elif ot_rec and ot_rec.state in ('draft', 'to_approve_manager'):
                    ot_rec.unlink()
        return res
