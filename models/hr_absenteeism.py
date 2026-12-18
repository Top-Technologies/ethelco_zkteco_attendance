# -*- coding: utf-8 -*-
import logging
from datetime import datetime, timedelta
from odoo import models, fields, api, _
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


class ZkAbsenteeism(models.Model):
    _name = 'zk.absenteeism'
    _description = 'Employee Absenteeism Record'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date desc, employee_id asc'

    name = fields.Char(string='Reference', required=True, copy=False, readonly=True, default=lambda self: _('New'))
    employee_id = fields.Many2one('hr.employee', string='Employee', required=True, index=True, tracking=True)
    department_id = fields.Many2one('hr.department', string='Department', related='employee_id.department_id', store=True, readonly=True)
    manager_id = fields.Many2one('hr.employee', string='Manager', related='employee_id.parent_id', store=True, readonly=True)
    company_id = fields.Many2one('res.company', string='Company', related='employee_id.company_id', store=True)

    date = fields.Date(string='Absence Date', required=True, default=fields.Date.context_today, index=True, tracking=True)
    
    # Absent Days to Hours conversion (Monday to Friday is standard 8.0 hours)
    absent_days = fields.Float(
        string='Absent Days',
        default=1.0,
        digits=(4, 2),
        tracking=True,
        help="Number of absent working days (e.g. 1.0 day)."
    )
    hours_per_day = fields.Float(
        string='Standard Hours/Day',
        default=8.0,
        digits=(4, 2),
        help="Standard working hours per day (default 8.0 hours for Monday to Friday)."
    )
    working_hours_lost = fields.Float(
        string='Absent Hours Lost',
        digits=(6, 2),
        compute='_compute_hours_lost',
        inverse='_inverse_hours_lost',
        store=True,
        tracking=True,
        help="Total absent hours automatically calculated as (Absent Days * Hours/Day)."
    )

    state = fields.Selection([
        ('draft', 'Draft / Auto-Detected'),
        ('to_approve', 'Pending Manager Approval'),
        ('approved', 'Approved (Unexcused)'),
        ('excused', 'Approved (Excused)'),
        ('paid', 'Paid / Deducted in Payroll'),
        ('leave', 'Approved Leave / Time Off'),
        ('refused', 'Refused / Disputed')
    ], string='Status', default='to_approve', required=True, tracking=True, index=True)

    # Payroll Settlement tracking
    is_paid = fields.Boolean(string='Settled / Deducted in Payroll', default=False, tracking=True, index=True)
    payslip_id = fields.Many2one('hr.payslip', string='Settled in Payslip', readonly=True, copy=False, index=True)
    paid_date = fields.Date(string='Payroll Payment Date', readonly=True, copy=False)
    previous_state = fields.Char(string='Previous State', copy=False)

    manager_approved_by = fields.Many2one('res.users', string='Approved By', readonly=True, copy=False)
    manager_approval_date = fields.Datetime(string='Approval Date', readonly=True, copy=False)
    refusal_reason = fields.Text(string='Refusal Reason')

    reason = fields.Text(string='Reason / Justification')
    action_taken = fields.Char(string='HR Action Taken')

    _sql_constraints = [
        ('employee_absent_date_unique', 'unique(employee_id, date)', 'An absence record already exists for this employee on this date!')
    ]

    @api.model
    def create(self, vals):
        if vals.get('name', _('New')) == _('New'):
            vals['name'] = self.env['ir.sequence'].next_by_code('zk.absenteeism') or _('New')
        return super(ZkAbsenteeism, self).create(vals)

    @api.depends('absent_days', 'hours_per_day')
    def _compute_hours_lost(self):
        for rec in self:
            hpd = rec.hours_per_day or 8.0
            rec.working_hours_lost = round((rec.absent_days or 0.0) * hpd, 2)

    def _inverse_hours_lost(self):
        for rec in self:
            hpd = rec.hours_per_day or 8.0
            if hpd > 0:
                rec.absent_days = round((rec.working_hours_lost or 0.0) / hpd, 2)

    def action_submit(self):
        """Submit for Manager Approval."""
        self.write({'state': 'to_approve'})

    def _check_is_manager(self, employee):
        user = self.env.user
        if self.env.is_superuser() or user.id in (1, 2) or user.has_group('base.group_system'):
            return True
        user_employees = self.env['hr.employee'].search([('user_id', '=', user.id)])
        if not user_employees:
            return False
        return bool(
            employee.parent_id.id in user_employees.ids
            or (employee.parent_id and employee.parent_id.user_id.id == user.id)
            or (employee.department_id and employee.department_id.manager_id.id in user_employees.ids)
            or (employee.department_id and employee.department_id.manager_id.user_id.id == user.id)
        )

    def action_manager_approve(self):
        """Manager approves the employee's absent hours."""
        for rec in self:
            if not self._check_is_manager(rec.employee_id):
                raise UserError(_("You are not authorized to approve absenteeism for %s. Only their direct manager or HR can approve.") % rec.employee_id.name)
            rec.write({
                'state': 'approved',
                'manager_approved_by': self.env.user.id,
                'manager_approval_date': fields.Datetime.now()
            })

    def action_mark_excused(self):
        """Manager or HR approves the absence as excused."""
        for rec in self:
            if not self._check_is_manager(rec.employee_id):
                raise UserError(_("You are not authorized to excuse absenteeism for %s. Only their direct manager or HR can approve.") % rec.employee_id.name)
            rec.write({
                'state': 'excused',
                'manager_approved_by': self.env.user.id,
                'manager_approval_date': fields.Datetime.now()
            })

    def action_refuse(self):
        """Manager refuses / disputes the absence record."""
        for rec in self:
            if not self._check_is_manager(rec.employee_id):
                raise UserError(_("You are not authorized to reject absenteeism for %s. Only their direct manager or HR can reject.") % rec.employee_id.name)
        self.write({'state': 'refused'})

    def action_reset_draft(self):
        self.write({
            'state': 'draft',
            'manager_approved_by': False,
            'manager_approval_date': False,
            'refusal_reason': False
        })

    @api.model
    def action_generate_daily_absenteeism(self, target_date=None):
        """
        Detect missing attendance for scheduled working days (Mon-Sat).
        Sunday (weekday 6) is strictly omitted (no work).
        Generates both hr.attendance (status=absent) and zk.absenteeism records.
        """
        if not target_date:
            target_date = fields.Date.today() - timedelta(days=1)
        elif isinstance(target_date, str):
            target_date = fields.Date.from_string(target_date)

        weekday = target_date.weekday()  # 0=Monday, 5=Saturday, 6=Sunday

        # 1. Weekend rule: Strictly OMIT Saturday (5) & Sunday (6) (no work scheduled, records only if punched)
        if weekday in (5, 6):
            _logger.info("Skipping Weekend (%s, weekday %s) - no absent records generated for Saturday or Sunday.", target_date, weekday)
            return 0

        # Monday(0) through Friday(4) are active working days
        day_start = datetime.combine(target_date, datetime.min.time())
        day_end = datetime.combine(target_date, datetime.max.time())

        employees = self.env['hr.employee'].search([
            ('active', '=', True),
            ('company_id', '=', self.env.company.id)
        ])

        created_records = self.browse()
        Attendance = self.env['hr.attendance']
        LogModel = self.env['zk.attendance.log']

        for emp in employees:
            lost_hours = 8.0
            shift = emp.get_shift_for_date(target_date) if emp.has_shift else False
            policy = emp.work_policy_id

            if shift:
                lost_hours = shift.standard_hours or 8.0
                start_hour = shift.work_begins or 8.0
            elif policy:
                lost_hours = policy.standard_hours or 8.0
                start_hour = policy.work_begins or 8.0
            elif emp.resource_calendar_id:
                calendar = emp.resource_calendar_id
                lost_hours = calendar.hours_per_day or 8.0
                start_hour = 8.0
            else:
                start_hour = 8.0

            # Check if employee has any non-absent attendance record on this day
            att_present = Attendance.search([
                ('employee_id', '=', emp.id),
                ('attendance_status', '!=', 'absent'),
                ('check_in', '>=', day_start),
                ('check_in', '<=', day_end)
            ], limit=1)

            if att_present:
                # Employee punched or attended!
                continue

            # Check if employee has any punch in raw logs on this day
            punch_count = LogModel.search_count([
                ('employee_id', '=', emp.id),
                ('punch_time', '>=', day_start),
                ('punch_time', '<=', day_end)
            ])

            if punch_count > 0:
                # Employee punched on the device! Process their punches rather than marking absent
                unprocessed = LogModel.search([
                    ('employee_id', '=', emp.id),
                    ('punch_time', '>=', day_start),
                    ('punch_time', '<=', day_end),
                    ('state', 'in', ('draft', 'error'))
                ])
                if unprocessed:
                    unprocessed.action_process_log()
                continue

            # Employee had NO punch and NO present attendance on this Mon-Sat working day:
            # Mark as ABSENT!
            status = 'to_approve'
            # Check for approved time off / leave
            leave = False
            if 'hr.leave' in self.env:
                leave = self.env['hr.leave'].search([
                    ('employee_id', '=', emp.id),
                    ('state', 'in', ('validate', 'validate1')),
                    ('date_from', '<=', day_end),
                    ('date_to', '>=', day_start)
                ], limit=1)

            if leave:
                # Employee is on approved leave (e.g. Annual Leave, Sick Time Off, etc.)
                # Attendance status MUST say 'On Leave' (not absent, present, or missing punch)
                # and mention the configured leave type name.
                start_dt = datetime.combine(target_date, datetime.min.time()) + timedelta(hours=start_hour)
                existing_att = Attendance.search([
                    ('employee_id', '=', emp.id),
                    ('check_in', '>=', day_start),
                    ('check_in', '<=', day_end)
                ], limit=1)

                if not existing_att:
                    Attendance.create({
                        'employee_id': emp.id,
                        'check_in': start_dt,
                        'check_out': start_dt,
                        'attendance_status': 'on_leave',
                        'punch_source': 'leave',
                        'leave_id': leave.id,
                        'leave_type_id': leave.holiday_status_id.id,
                        'leave_type_name': leave.holiday_status_id.name,
                        'shift_id': shift.id if shift else False,
                    })
                else:
                    existing_att.write({
                        'attendance_status': 'on_leave',
                        'leave_id': leave.id,
                        'leave_type_id': leave.holiday_status_id.id,
                        'leave_type_name': leave.holiday_status_id.name,
                    })

                # Existing absenteeism record if any should be excused / leave (0 lost hours)
                existing_abs = self.search([
                    ('employee_id', '=', emp.id),
                    ('date', '=', target_date)
                ], limit=1)
                if existing_abs:
                    existing_abs.write({
                        'state': 'leave',
                        'reason': _("Approved Time Off: %s") % leave.holiday_status_id.name,
                        'working_hours_lost': 0.0,
                        'absent_days': 0.0,
                    })
                continue

            # Employee had NO punch and NO approved leave on scheduled Mon-Fri work day:
            # Mark as ABSENT!
            status = 'to_approve'

            # 1. Create or ensure hr.attendance absent record
            existing_att = Attendance.search([
                ('employee_id', '=', emp.id),
                ('check_in', '>=', day_start),
                ('check_in', '<=', day_end)
            ], limit=1)

            if not existing_att:
                start_dt = datetime.combine(target_date, datetime.min.time()) + timedelta(hours=start_hour)
                Attendance.create({
                    'employee_id': emp.id,
                    'check_in': start_dt,
                    'check_out': start_dt,
                    'attendance_status': 'absent',
                    'punch_source': 'absent',
                    'shift_id': shift.id if shift else False,
                })
            elif existing_att.attendance_status != 'absent' and not existing_att.check_out and existing_att.worked_hours == 0:
                existing_att.write({
                    'attendance_status': 'absent',
                    'punch_source': 'absent',
                    'check_out': existing_att.check_in,
                })

            # 2. Create zk.absenteeism record if not existing
            existing_abs = self.search([
                ('employee_id', '=', emp.id),
                ('date', '=', target_date)
            ], limit=1)

            if not existing_abs:
                abs_vals = {
                    'employee_id': emp.id,
                    'date': target_date,
                    'absent_days': 1.0,
                    'hours_per_day': lost_hours,
                    'working_hours_lost': lost_hours,
                    'state': status,
                    'reason': _("Auto-detected: No biometric punch or attendance logged on scheduled work day (Mon-Fri 8h/day standard).")
                }
                created_records |= self.create(abs_vals)

        return len(created_records)

    @api.model
    def action_generate_absenteeism_range(self, date_from, date_to):
        """Generate absent records for a date range, skipping weekends (Saturday and Sunday)."""
        if isinstance(date_from, str):
            date_from = fields.Date.from_string(date_from)
        if isinstance(date_to, str):
            date_to = fields.Date.from_string(date_to)

        curr_date = date_from
        total_created = 0
        while curr_date <= date_to:
            if curr_date.weekday() not in (5, 6):  # Skip Saturday (5) and Sunday (6)
                total_created += self.action_generate_daily_absenteeism(curr_date)
            curr_date += timedelta(days=1)
        return total_created
