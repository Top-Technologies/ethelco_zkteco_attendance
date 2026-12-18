# -*- coding: utf-8 -*-
import logging
from datetime import datetime, timedelta
import pytz

from odoo import models, fields, api, _

_logger = logging.getLogger(__name__)


class ZkAttendanceLog(models.Model):
    _name = 'zk.attendance.log'
    _description = 'Biometric Attendance Raw Punch Log'
    _order = 'punch_time desc, id desc'

    device_id = fields.Many2one('zk.device', string='Device', required=True, ondelete='cascade', index=True)
    device_user_id = fields.Char(string='Device PIN / User ID', required=True, index=True)
    employee_id = fields.Many2one('hr.employee', string='Employee', compute='_compute_employee', store=True, readonly=False, index=True)
    department_id = fields.Many2one('hr.department', string='Department', related='employee_id.department_id', store=True, readonly=True)
    shift_id = fields.Many2one('zk.shift', string='Assigned Shift', compute='_compute_shift', store=True, readonly=False, index=True)
    punch_time = fields.Datetime(string='Punch Timestamp', required=True, index=True)
    punch_type = fields.Selection([
        ('0', 'Check-In'),
        ('1', 'Check-Out'),
        ('2', 'Break-Out'),
        ('3', 'Break-In'),
        ('4', 'Overtime-In'),
        ('5', 'Overtime-Out'),
        ('255', 'General / Unspecified'),
        ('unknown', 'Unspecified / Auto')
    ], string='Punch Type', default='unknown', required=True)
    state = fields.Selection([
        ('draft', 'Pending'),
        ('synced', 'Synced to Attendance'),
        ('ignored', 'Ignored (Duplicate)'),
        ('error', 'Matching Error')
    ], string='Sync Status', default='draft', index=True, required=True)
    attendance_id = fields.Many2one('hr.attendance', string='Attendance Record', ondelete='set null')
    error_message = fields.Text(string='Processing Notes / Error')
    company_id = fields.Many2one('res.company', string='Company', related='device_id.company_id', store=True)

    @api.depends('device_user_id')
    def _compute_employee(self):
        Employee = self.env['hr.employee']
        for log in self:
            if not log.employee_id and log.device_user_id:
                uid = log.device_user_id.strip()
                emp = Employee.search([
                    '|', '|',
                    ('zk_user_id', '=', uid),
                    ('barcode', '=', uid),
                    ('pin', '=', uid)
                ], limit=1)
                log.employee_id = emp.id if emp else False

    @api.depends('employee_id', 'punch_time')
    def _compute_shift(self):
        for log in self:
            if log.employee_id and log.punch_time:
                log.shift_id = log.employee_id.get_shift_for_date(log.punch_time.date())
            else:
                log.shift_id = False

    def action_reprocess_log(self):
        """Action button to reprocess selected logs."""
        self.write({'state': 'draft', 'error_message': False})
        return self.action_process_log()

    def action_process_log(self):
        """Processes raw punch logs into standard hr.attendance records with cross-midnight shift support.
        RULE:
        - 1st punch of the day/shift = Check-In. Exactly 1 attendance record per day/shift.
          If only 1 punch exists, check_out is False and status is 'missing_punch'.
        - 2nd punch = Check-Out, status becomes 'present'.
        - 3rd, 4th, 5th+ punches on the same day = Keep updating Check-Out to the latest punch!
        """
        Attendance = self.env['hr.attendance']
        Employee = self.env['hr.employee']

        # Process in chronological order
        logs_to_process = self.sorted(key=lambda r: (r.punch_time, r.id))

        for log in logs_to_process:
            try:
                with self.env.cr.savepoint():
                    # 1. Resolve employee if not linked
                    if not log.employee_id:
                        uid = log.device_user_id.strip()
                        emp = Employee.search([
                            '|', '|',
                            ('zk_user_id', '=', uid),
                            ('barcode', '=', uid),
                            ('pin', '=', uid)
                        ], limit=1)
                        if emp:
                            log.employee_id = emp.id
                        else:
                            log.write({
                                'state': 'error',
                                'error_message': _("No employee found with Biometric PIN, Barcode, or PIN matching '%s'.") % uid
                            })
                            continue

                    emp = log.employee_id

                    # Determine local punch date according to employee timezone
                    tz_name = emp.tz or emp.user_id.tz or self.env.user.tz or 'UTC'
                    try:
                        tz = pytz.timezone(tz_name)
                        punch_dt_local = pytz.utc.localize(log.punch_time).astimezone(tz)
                        punch_date = punch_dt_local.date()
                        # Calculate day range in UTC
                        day_start_local = tz.localize(datetime.combine(punch_date, datetime.min.time()))
                        day_end_local = tz.localize(datetime.combine(punch_date, datetime.max.time()))
                        day_start_utc = day_start_local.astimezone(pytz.utc).replace(tzinfo=None)
                        day_end_utc = day_end_local.astimezone(pytz.utc).replace(tzinfo=None)
                    except Exception:
                        punch_date = log.punch_time.date()
                        day_start_utc = datetime.combine(punch_date, datetime.min.time())
                        day_end_utc = datetime.combine(punch_date, datetime.max.time())

                    # OVERRIDE ABSENT RECORDS:
                    # If this employee has an absent attendance record or absenteeism record on this date,
                    # remove it because a real punch was downloaded/found!
                    absent_atts = Attendance.search([
                        ('employee_id', '=', emp.id),
                        ('attendance_status', '=', 'absent'),
                        ('check_in', '>=', day_start_utc),
                        ('check_in', '<=', day_end_utc)
                    ])
                    if absent_atts:
                        _logger.info("Overriding absent attendance record(s) for employee %s on %s with biometric punch", emp.name, punch_date)
                        absent_atts.unlink()

                    absent_records = self.env['zk.absenteeism'].search([
                        ('employee_id', '=', emp.id),
                        ('date', '=', punch_date)
                    ])
                    if absent_records:
                        _logger.info("Removing zk.absenteeism record for employee %s on %s due to biometric punch", emp.name, punch_date)
                        absent_records.unlink()

                    assigned_shift = emp.get_shift_for_date(punch_date)

                    # 2. Check if this punch belongs to an open overnight night shift from yesterday
                    target_att = False
                    open_night = Attendance.search([
                        ('employee_id', '=', emp.id),
                        ('is_night_shift', '=', True),
                        ('check_in', '<=', log.punch_time),
                        ('check_in', '>=', log.punch_time - timedelta(hours=18)),
                        ('attendance_status', '!=', 'absent')
                    ], order='check_in desc', limit=1)

                    if open_night:
                        # If the night shift started yesterday and this punch is within 18h
                        target_att = open_night

                    # 3. If not an overnight night shift, search for attendance records on this calendar day
                    if not target_att:
                        existing_atts = Attendance.search([
                            ('employee_id', '=', emp.id),
                            ('check_in', '>=', day_start_utc),
                            ('check_in', '<=', day_end_utc),
                            ('attendance_status', '!=', 'absent')
                        ], order='check_in asc')

                        if existing_atts:
                            target_att = existing_atts[0]
                            # Clean up and merge any duplicate records on the same day into target_att
                            if len(existing_atts) > 1:
                                for dup in existing_atts[1:]:
                                    dup_out = dup.check_out or dup.check_in
                                    if not target_att.check_out or dup_out > target_att.check_out:
                                        target_att.check_out = dup_out
                                        target_att.check_out_device_id = dup.check_out_device_id or dup.check_in_device_id
                                        target_att.check_out_log_id = dup.check_out_log_id or dup.check_in_log_id
                                    # Relink raw logs pointing to duplicate record
                                    self.env['zk.attendance.log'].search([('attendance_id', '=', dup.id)]).write({'attendance_id': target_att.id})
                                    dup.unlink()

                    # 4. Process the punch into target_att
                    if not target_att:
                        # FIRST PUNCH of the day/shift: becomes Check-In
                        target_att = Attendance.create({
                            'employee_id': emp.id,
                            'check_in': log.punch_time,
                            'check_out': False,
                            'check_in_device_id': log.device_id.id,
                            'check_in_log_id': log.id,
                            'punch_source': 'biometric',
                            'attendance_status': 'missing_punch',
                            'hr_exception_state': 'pending_hr',
                            'shift_id': assigned_shift.id if assigned_shift else False,
                        })
                        log.write({
                            'state': 'synced',
                            'attendance_id': target_att.id,
                            'error_message': False
                        })
                    else:
                        # SUBSEQUENT PUNCH (2nd, 3rd, 4th, 5th...): update Check-Out only
                        if log.punch_time > target_att.check_in:
                            sec_since_in = (log.punch_time - target_att.check_in).total_seconds()
                            if sec_since_in < 10 and not target_att.check_out:
                                # Accidental double-tap within 10 seconds of check-in
                                log.write({
                                    'state': 'synced',
                                    'attendance_id': target_att.id,
                                    'error_message': _("Identical double-tap scan linked to check-in.")
                                })
                                continue

                            # 4-Punch Sequential Recognition:
                            # 1st = check_in, 2nd = lunch_out, 3rd = lunch_in, 4th+ = check_out
                            vals_to_write = {}
                            if not target_att.lunch_out and not target_att.check_out:
                                vals_to_write = {
                                    'lunch_out': log.punch_time,
                                    'lunch_out_device_id': log.device_id.id,
                                    'lunch_out_log_id': log.id,
                                    'hr_exception_state': 'pending_hr',
                                }
                            elif not target_att.lunch_in and not target_att.check_out:
                                vals_to_write = {
                                    'lunch_in': log.punch_time,
                                    'lunch_in_device_id': log.device_id.id,
                                    'lunch_in_log_id': log.id,
                                    'hr_exception_state': 'pending_hr',
                                }
                            elif not target_att.check_out or log.punch_time >= target_att.check_out:
                                vals_to_write = {
                                    'check_out': log.punch_time,
                                    'check_out_device_id': log.device_id.id,
                                    'check_out_log_id': log.id,
                                    'attendance_status': 'present',
                                    'hr_exception_state': 'none',
                                }
                            if vals_to_write:
                                if not target_att.shift_id and assigned_shift:
                                    vals_to_write['shift_id'] = assigned_shift.id
                                target_att.with_context(skip_hr_audit=True).write(vals_to_write)
                                log.write({
                                    'state': 'synced',
                                    'attendance_id': target_att.id,
                                    'error_message': False
                                })
                            else:
                                log.write({
                                    'state': 'synced',
                                    'attendance_id': target_att.id,
                                    'error_message': _("Intermediate scan on same day.")
                                })

                        elif log.punch_time < target_att.check_in:
                            # Punch arrived out of order and is earlier than current check_in
                            if not target_att.check_out:
                                target_att.write({
                                    'check_out': target_att.check_in,
                                    'check_out_device_id': target_att.check_in_device_id.id if target_att.check_in_device_id else False,
                                    'check_out_log_id': target_att.check_in_log_id.id if target_att.check_in_log_id else False,
                                    'check_in': log.punch_time,
                                    'check_in_device_id': log.device_id.id,
                                    'check_in_log_id': log.id,
                                    'attendance_status': 'present',
                                })
                            else:
                                target_att.write({
                                    'check_in': log.punch_time,
                                    'check_in_device_id': log.device_id.id,
                                    'check_in_log_id': log.id,
                                })
                            log.write({
                                'state': 'synced',
                                'attendance_id': target_att.id,
                                'error_message': False
                            })
                        else:
                            # Exact duplicate timestamp
                            log.write({
                                'state': 'synced',
                                'attendance_id': target_att.id,
                                'error_message': _("Duplicate scan timestamp.")
                            })

            except Exception as e:
                _logger.error("Error processing biometric log #%s: %s", log.id, str(e))
                log.write({
                    'state': 'error',
                    'error_message': str(e)
                })
