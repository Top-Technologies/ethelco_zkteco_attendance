# -*- coding: utf-8 -*-
import logging
from datetime import datetime, timedelta
import pytz

from odoo import models, fields, api, _
from odoo.exceptions import UserError, ValidationError

_logger = logging.getLogger(__name__)

try:
    from zk import ZK, const
    HAS_PYZK = True
except ImportError:
    HAS_PYZK = False
    _logger.warning("pyzk library not found. Install it via 'pip install pyzk'")


class ZkDevice(models.Model):
    _name = 'zk.device'
    _description = 'ZKTeco Biometric Device'
    _order = 'name asc'

    name = fields.Char(string='Device Name', required=True, help="Friendly name for the device (e.g. Main Entrance)")
    connection_type = fields.Selection([
        ('push', 'ADMS Push (Cloud Server)'),
        ('pull', 'Direct Socket (Port 4370 / pyzk)')
    ], string='Connection Mode', default='push', required=True,
       help="ADMS Push: Device pushes data over HTTP directly to Odoo (ideal for AWS / Cloud hosting).\n"
            "Direct Socket: Odoo connects directly to device IP on port 4370 (for local LAN or VPN).")
    ip_address = fields.Char(string='IP Address', default='0.0.0.0', help="IP address of the ZKTeco device (recorded automatically in ADMS push mode)")
    port = fields.Integer(string='Port', default=4370, help="Communication port (Default: 4370)")
    timeout = fields.Integer(string='Timeout (sec)', default=15, help="Connection timeout in seconds")
    protocol = fields.Selection([
        ('tcp', 'TCP'),
        ('udp', 'UDP')
    ], string='Protocol', default='tcp', required=True)
    password = fields.Integer(string='Comm Key / Password', default=0, help="Device communication key (usually 0)")
    state = fields.Selection([
        ('draft', 'Not Connected'),
        ('connected', 'Connected / Ready'),
        ('error', 'Connection Error')
    ], string='Status', default='draft', readonly=True)

    # Device Metadata fetched from hardware
    device_serial = fields.Char(string='Serial Number', index=True, help="Unique hardware serial number of the device.")
    firmware_version = fields.Char(string='Firmware Version', readonly=True)
    platform = fields.Char(string='Platform', readonly=True)
    device_name_hardware = fields.Char(string='Hardware Device Name', readonly=True)
    mac_address = fields.Char(string='MAC Address', readonly=True)
    user_count = fields.Integer(string='Enrolled Users', readonly=True)
    fingerprint_count = fields.Integer(string='Fingerprints Count', readonly=True)
    face_count = fields.Integer(string='Face Count', readonly=True)
    log_count = fields.Integer(string='Stored Punch Logs', readonly=True)

    # Sync Configuration
    auto_sync = fields.Boolean(string='Auto Sync (Cron)', default=True, help="Include this device in automated scheduled sync")
    last_sync_date = fields.Datetime(string='Last Sync Date', readonly=True)
    clear_after_download = fields.Boolean(
        string='Clear Logs After Download',
        default=False,
        help="If checked, attendance records stored on the device memory will be cleared after successful download to free up memory."
    )
    pairing_strategy = fields.Selection([
        ('auto', 'Auto-Pair Sequential (First in, Last out)'),
        ('punch_state', 'Strict Punch State (0=In, 1=Out)'),
        ('interval', 'Time Threshold Interval (min 5 mins)')
    ], string='Pairing Strategy', default='auto', required=True,
       help="Method used to pair device punches into Odoo check-in / check-out records.")

    min_punch_interval = fields.Integer(
        string='Min Punch Interval (Minutes)',
        default=5,
        help="Ignore consecutive punches within this interval to prevent duplicate scans."
    )

    # Relational fields
    company_id = fields.Many2one('res.company', string='Company', default=lambda self: self.env.company)
    branch_id = fields.Many2one('res.company', string='Branch', help="Branch / Shop where this biometric device is installed.")
    user_ids = fields.One2many('zk.device.user', 'device_id', string='Machine User List')
    log_ids = fields.One2many('zk.attendance.log', 'device_id', string='Raw Logs')
    total_logs = fields.Integer(string='Total Downloaded Logs', compute='_compute_total_logs')

    @api.depends('log_ids')
    def _compute_total_logs(self):
        for rec in self:
            rec.total_logs = len(rec.log_ids)

    def action_view_punches(self):
        self.ensure_one()
        return {
            'name': _("Biometric Punches - %s") % self.name,
            'type': 'ir.actions.act_window',
            'res_model': 'zk.attendance.log',
            'view_mode': 'list,form,pivot',
            'domain': [('device_id', '=', self.id)],
            'context': {'default_device_id': self.id}
        }

    def _get_zk_instance(self):
        """Helper to create and configure a ZK object."""
        self.ensure_one()
        if not HAS_PYZK:
            raise UserError(_("The 'pyzk' library is not installed in the Python environment. Please run 'pip install pyzk'."))
        
        force_udp = (self.protocol == 'udp')
        zk = ZK(
            self.ip_address,
            port=self.port,
            timeout=self.timeout,
            password=self.password,
            force_udp=force_udp,
            ommit_ping=True
        )
        return zk

    def _format_zk_error(self, error):
        """Translate raw socket / pyzk exceptions into clear actionable diagnostics."""
        err_msg = str(error)
        extra = []
        if "Broken pipe" in err_msg or "Errno 32" in err_msg or "111" in err_msg:
            extra.append(_(
                "Port %s on %s refused the connection (Broken pipe)."
            ) % (self.port, self.ip_address))
            extra.append(_(
                "1. Verify Physical Device IP: Check the IP displayed on the machine screen (Menu -> Comm. -> Ethernet or Wireless). If DHCP is enabled, the device's IP may have changed."
            ))
            extra.append(_(
                "2. Clear Locked Session: ZKTeco devices only allow ONE concurrent connection. If a previous session remained open or hung, reboot the biometric device (power off/on) to release the socket."
            ))
            extra.append(_(
                "3. Try Switching Protocol: If Protocol is set to TCP, change it to UDP (or vice versa), save, and click 'Test Connection'."
            ))
            extra.append(_(
                "4. Check IP Conflict: Ensure your computer's network adapter does not share the same IP as %s, and that both are on the same subnet."
            ) % self.ip_address)
        elif "timed out" in err_msg.lower():
            extra.append(_(
                "The connection timed out after %s seconds. Check that the device is powered on, connected to the network, and reachable."
            ) % self.timeout)
            extra.append(_(
                "Tip: Try switching between TCP and UDP, or increasing the Timeout value."
            ))
        elif "unauth" in err_msg.lower():
            extra.append(_(
                "Authentication failed. Verify that the 'Comm Key / Password' (%s) matches the Comm Key configured in the hardware menu (Menu -> Comm. -> PC Connection -> Comm Key, default is 0)."
            ) % self.password)

        if extra:
            return _("Connection failed to device %s (%s:%s):\n\n%s\n\n%s") % (
                self.name, self.ip_address, self.port, err_msg, "\n".join(extra)
            )
        return _("Connection failed to device %s (%s:%s):\n%s") % (
            self.name, self.ip_address, self.port, err_msg
        )

    def action_test_connection(self):
        """Connect to device, fetch device info, and update state."""
        self.ensure_one()
        if self.connection_type == 'push':
            if self.last_sync_date:
                return {
                    'type': 'ir.actions.client',
                    'tag': 'display_notification',
                    'params': {
                        'title': _("ADMS Push Connected"),
                        'message': _("Device '%s' (S/N: %s) is active and communicating via ADMS Push. Last communication: %s.") % (
                            self.name, self.device_serial or 'N/A', self.last_sync_date.strftime('%Y-%m-%d %H:%M:%S')
                        ),
                        'sticky': False,
                        'type': 'success',
                    }
                }
            else:
                return {
                    'type': 'ir.actions.client',
                    'tag': 'display_notification',
                    'params': {
                        'title': _("Waiting for ADMS Push"),
                        'message': _(
                            "Device '%s' is configured for ADMS Push. In the device menu (Comm -> Cloud Server Setting), set Server Address to your Odoo domain/IP and port. The device will connect automatically."
                        ) % self.name,
                        'sticky': True,
                        'type': 'warning',
                    }
                }

        zk = self._get_zk_instance()
        conn = None
        try:
            _logger.info("Connecting to ZKTeco device %s (%s:%s)...", self.name, self.ip_address, self.port)
            conn = zk.connect()
            conn.disable_device()

            # Read device metadata
            serial = conn.get_serialnumber() or ''
            firmware = conn.get_firmware_version() or ''
            platform_str = conn.get_platform() or ''
            dev_name = conn.get_device_name() or ''
            mac = conn.get_mac() or ''

            users = conn.get_users()
            user_len = len(users) if users else 0

            records = conn.get_attendance()
            rec_len = len(records) if records else 0

            conn.enable_device()

            self.write({
                'state': 'connected',
                'device_serial': serial,
                'firmware_version': firmware,
                'platform': platform_str,
                'device_name_hardware': dev_name,
                'mac_address': mac,
                'user_count': user_len,
                'log_count': rec_len,
            })

            return {
                'type': 'ir.actions.client',
                'tag': 'display_notification',
                'params': {
                    'title': _("Connection Successful!"),
                    'message': _("Connected to %s (S/N: %s, Users: %d, Logs: %d)") % (
                        self.name, serial, user_len, rec_len
                    ),
                    'sticky': False,
                    'type': 'success',
                }
            }

        except Exception as e:
            self.write({'state': 'error'})
            _logger.error("Failed to connect to ZKTeco device %s: %s", self.name, str(e))
            raise UserError(self._format_zk_error(e))
        finally:
            if conn:
                try:
                    conn.enable_device()
                    conn.disconnect()
                except Exception:
                    pass

    def action_download_attendance(self):
        """Download attendance records from device and ingest into hr.attendance."""
        self.ensure_one()
        if self.connection_type == 'push':
            return {
                'type': 'ir.actions.client',
                'tag': 'display_notification',
                'params': {
                    'title': _("ADMS Push Active"),
                    'message': _("This device pushes punches to Odoo automatically in real-time when employees scan. Click the 'Punches' smart button to view all downloaded logs."),
                    'sticky': False,
                    'type': 'info',
                }
            }

        zk = self._get_zk_instance()
        conn = None
        new_logs_count = 0
        try:
            _logger.info("Downloading attendance from %s (%s)...", self.name, self.ip_address)
            conn = zk.connect()
            conn.disable_device()

            attendances = conn.get_attendance()
            _logger.info("Fetched %s attendance records from device %s", len(attendances) if attendances else 0, self.name)

            if attendances:
                LogModel = self.env['zk.attendance.log']
                created_logs = LogModel.browse()

                for att in attendances:
                    # att attributes: user_id, timestamp, punch, status
                    user_id_str = str(att.user_id).strip()
                    punch_time = att.timestamp
                    raw_punch = str(att.punch).strip() if hasattr(att, 'punch') else 'unknown'
                    valid_punches = ('0', '1', '2', '3', '4', '5', '255')
                    punch_type = raw_punch if raw_punch in valid_punches else 'unknown'

                    # Check if this exact record already exists
                    existing = LogModel.search([
                        ('device_id', '=', self.id),
                        ('device_user_id', '=', user_id_str),
                        ('punch_time', '=', punch_time)
                    ], limit=1)

                    if not existing:
                        log_rec = LogModel.create({
                            'device_id': self.id,
                            'device_user_id': user_id_str,
                            'punch_time': punch_time,
                            'punch_type': punch_type,
                            'state': 'draft',
                        })
                        created_logs |= log_rec
                        new_logs_count += 1

                # Process all newly downloaded logs into hr.attendance
                if created_logs:
                    created_logs.action_process_log()

                # Clear device memory if requested
                if self.clear_after_download:
                    conn.clear_attendance()
                    _logger.info("Cleared attendance logs on device %s", self.name)

            self.write({
                'state': 'connected',
                'last_sync_date': fields.Datetime.now(),
                'log_count': 0 if self.clear_after_download else len(attendances or []),
            })

            conn.enable_device()

            return {
                'type': 'ir.actions.client',
                'tag': 'display_notification',
                'params': {
                    'title': _("Download Complete"),
                    'message': _("Successfully fetched %d new punches from %s.") % (new_logs_count, self.name),
                    'sticky': False,
                    'type': 'success',
                }
            }

        except Exception as e:
            self.write({'state': 'error'})
            _logger.error("Error downloading attendance from %s: %s", self.name, str(e))
            raise UserError(self._format_zk_error(e))
        finally:
            if conn:
                try:
                    conn.enable_device()
                    conn.disconnect()
                except Exception:
                    pass

    def action_sync_users(self):
        """Download enrolled users from device into Odoo."""
        self.ensure_one()
        zk = self._get_zk_instance()
        conn = None
        synced_count = 0
        try:
            conn = zk.connect()
            conn.disable_device()

            users = conn.get_users()
            DeviceUserModel = self.env['zk.device.user']
            EmployeeModel = self.env['hr.employee']

            for u in users:
                user_id_str = str(u.user_id).strip()
                name_str = (u.name or '').strip()
                card_str = str(u.card) if hasattr(u, 'card') else ''
                privilege_str = str(u.privilege) if hasattr(u, 'privilege') else '0'

                # Find or create device user
                device_user = DeviceUserModel.search([
                    ('device_id', '=', self.id),
                    ('device_user_id', '=', user_id_str)
                ], limit=1)

                # Try to auto-link with hr.employee
                employee = EmployeeModel.search([
                    '|',
                    ('zk_user_id', '=', user_id_str),
                    ('barcode', '=', user_id_str)
                ], limit=1)

                vals = {
                    'device_id': self.id,
                    'device_user_id': user_id_str,
                    'name': name_str or (employee.name if employee else _("User %s") % user_id_str),
                    'card_number': card_str,
                    'privilege': privilege_str,
                    'employee_id': employee.id if employee else False,
                }

                if device_user:
                    device_user.write(vals)
                else:
                    DeviceUserModel.create(vals)
                synced_count += 1

            self.write({
                'user_count': len(users),
                'state': 'connected'
            })
            conn.enable_device()

            return {
                'type': 'ir.actions.client',
                'tag': 'display_notification',
                'params': {
                    'title': _("Users Synchronized"),
                    'message': _("Successfully downloaded %d users from device %s.") % (synced_count, self.name),
                    'sticky': False,
                    'type': 'success',
                }
            }

        except Exception as e:
            self.write({'state': 'error'})
            raise UserError(self._format_zk_error(e))
        finally:
            if conn:
                try:
                    conn.enable_device()
                    conn.disconnect()
                except Exception:
                    pass

    def action_upload_users(self):
        """Upload enrolled employees from Odoo to the device."""
        self.ensure_one()
        employees = self.env['hr.employee'].search([
            ('zk_enabled', '=', True),
            ('zk_user_id', '!=', False)
        ])
        if not employees:
            raise UserError(_("No employees found with 'Biometric Enabled' and a valid 'Biometric PIN / ID'."))

        zk = self._get_zk_instance()
        conn = None
        uploaded = 0
        try:
            conn = zk.connect()
            conn.disable_device()

            for emp in employees:
                uid = int(emp.zk_user_id) if emp.zk_user_id.isdigit() else 0
                conn.set_user(
                    uid=uid,
                    name=emp.name[:24],  # ZKTeco limit
                    privilege=const.USER_DEFAULT,
                    password='',
                    group_id='',
                    user_id=str(emp.zk_user_id),
                    card=int(emp.barcode) if (emp.barcode and emp.barcode.isdigit()) else 0
                )
                uploaded += 1

            conn.enable_device()
            return {
                'type': 'ir.actions.client',
                'tag': 'display_notification',
                'params': {
                    'title': _("Upload Complete"),
                    'message': _("Uploaded %d employees to device %s.") % (uploaded, self.name),
                    'sticky': False,
                    'type': 'success',
                }
            }
        except Exception as e:
            raise UserError(_("Failed to upload employees to device %s:\n%s") % (self.name, str(e)))
        finally:
            if conn:
                try:
                    conn.enable_device()
                    conn.disconnect()
                except Exception:
                    pass

    def action_clear_attendance(self):
        """Clear all punch logs from device memory."""
        self.ensure_one()
        zk = self._get_zk_instance()
        conn = None
        try:
            conn = zk.connect()
            conn.disable_device()
            conn.clear_attendance()
            conn.enable_device()
            self.write({'log_count': 0})
            return {
                'type': 'ir.actions.client',
                'tag': 'display_notification',
                'params': {
                    'title': _("Device Logs Cleared"),
                    'message': _("Successfully cleared attendance logs on %s.") % self.name,
                    'sticky': False,
                    'type': 'warning',
                }
            }
        except Exception as e:
            raise UserError(_("Failed to clear device logs:\n%s") % str(e))
        finally:
            if conn:
                try:
                    conn.enable_device()
                    conn.disconnect()
                except Exception:
                    pass

    def action_restart_device(self):
        """Reboot the device remotely."""
        self.ensure_one()
        zk = self._get_zk_instance()
        conn = None
        try:
            conn = zk.connect()
            conn.restart()
            self.write({'state': 'draft'})
            return {
                'type': 'ir.actions.client',
                'tag': 'display_notification',
                'params': {
                    'title': _("Device Rebooting"),
                    'message': _("Reboot command sent to %s.") % self.name,
                    'sticky': False,
                    'type': 'info',
                }
            }
        except Exception as e:
            raise UserError(_("Failed to restart device:\n%s") % str(e))
        finally:
            if conn:
                try:
                    conn.disconnect()
                except Exception:
                    pass

    def action_sync_device_time(self):
        """Synchronize the hardware device's internal clock with the current server time."""
        self.ensure_one()
        zk = self._get_zk_instance()
        conn = None
        try:
            conn = zk.connect()
            now = datetime.now()
            conn.set_time(now)
            return {
                'type': 'ir.actions.client',
                'tag': 'display_notification',
                'params': {
                    'title': _("Clock Synchronized"),
                    'message': _("Device %s internal clock synchronized to server time (%s).") % (self.name, now.strftime('%Y-%m-%d %H:%M:%S')),
                    'sticky': False,
                    'type': 'success',
                }
            }
        except Exception as e:
            raise UserError(_("Failed to set device time:\n%s") % str(e))
        finally:
            if conn:
                try:
                    conn.disconnect()
                except Exception:
                    pass

    def action_generate_absent_records(self):
        """Manually trigger absent attendance record generation for Mon-Fri (skips weekends)."""
        self.ensure_one()
        today = fields.Date.today()
        if today.weekday() in (5, 6):
            raise UserError(_("Today is a weekend (off-day). Absent records are omitted on Saturdays and Sundays!"))
        
        created = self.env['zk.absenteeism'].action_generate_daily_absenteeism(today)
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _("Absent Records Generated"),
                'message': _("Checked employees for %s: %d absent records created/updated (Weekends omitted).") % (today, created),
                'sticky': False,
                'type': 'info',
            }
        }

    @api.model
    def cron_fetch_attendance_all_devices(self):
        """Cron job entry point: Poll all active devices with auto_sync enabled in direct pull mode."""
        devices = self.search([('auto_sync', '=', True), ('connection_type', '=', 'pull')])
        _logger.info("Cron: polling %d ZKTeco devices for attendance...", len(devices))
        for dev in devices:
            try:
                dev.action_download_attendance()
            except Exception as e:
                _logger.error("Cron failed fetching attendance from device %s: %s", dev.name, str(e))
