# -*- coding: utf-8 -*-
import logging
from datetime import datetime

from odoo import http, fields, _
from odoo.http import request, Response

_logger = logging.getLogger(__name__)


class ZkIclockController(http.Controller):

    def _get_device(self, sn):
        """Find or auto-register ZKTeco device by serial number."""
        if not sn:
            return None
        DeviceModel = request.env['zk.device'].sudo()
        device = DeviceModel.search([('device_serial', '=', sn)], limit=1)
        client_ip = request.httprequest.remote_addr or '0.0.0.0'

        if not device:
            # Check if there is an existing device without a serial number that we can bind
            unbound_device = DeviceModel.search([('device_serial', '=', False), ('connection_type', '=', 'push')], limit=1)
            if unbound_device:
                unbound_device.write({
                    'device_serial': sn,
                    'ip_address': client_ip,
                    'state': 'connected',
                    'last_sync_date': fields.Datetime.now(),
                })
                _logger.info("ADMS: Bound serial number %s to existing device %s", sn, unbound_device.name)
                return unbound_device

            # Otherwise auto-create a new push device
            device = DeviceModel.create({
                'name': f"ZKTeco Device ({sn})",
                'device_serial': sn,
                'connection_type': 'push',
                'ip_address': client_ip,
                'state': 'connected',
                'last_sync_date': fields.Datetime.now(),
            })
            _logger.info("ADMS: Auto-registered new ZKTeco device with Serial Number %s from %s", sn, client_ip)
        else:
            device.write({
                'state': 'connected',
                'last_sync_date': fields.Datetime.now(),
                'ip_address': client_ip,
            })
        return device

    @http.route('/iclock/cdata', type='http', auth='public', methods=['GET', 'POST'], csrf=False, save_session=False)
    def iclock_cdata(self, **kwargs):
        """
        ZKTeco ADMS IClock protocol handler:
        - GET /iclock/cdata?SN=...&options=all -> Device handshake & server configuration.
        - GET /iclock/cdata?SN=... -> Heartbeat ping.
        - POST /iclock/cdata?SN=...&table=ATTLOG -> Attendance punch upload.
        - POST /iclock/cdata?SN=...&table=USERINFO -> Enrolled users upload.
        """
        sn = kwargs.get('SN') or kwargs.get('sn')
        if not sn:
            for k, v in request.params.items():
                if k.lower() == 'sn':
                    sn = v
                    break

        if not sn:
            _logger.warning("ADMS /iclock/cdata called without SN: %s", request.httprequest.url)
            return Response("ERROR: Missing SN\n", status=400, content_type='text/plain')

        device = self._get_device(sn)

        # 1. Handle GET requests
        if request.httprequest.method == 'GET':
            # Handshake / options request
            if 'options' in kwargs or 'pushver' in kwargs:
                _logger.info("ADMS: Handshake received from device SN %s", sn)
                config_response = (
                    f"GET OPTION FROM: {sn}\n"
                    f"Stamp=9999\n"
                    f"OpStamp=0\n"
                    f"ErrorDelay=30\n"
                    f"Delay=10\n"
                    f"TransTimes=00:00;14:05\n"
                    f"TransInterval=1\n"
                    f"TransFlag=1111000000\n"
                    f"TimeZone=3\n"
                    f"Realtime=1\n"
                    f"Encrypt=0\n"
                    f"ServerVersion=3.0.1\n"
                )
                return Response(config_response, status=200, content_type='text/plain; charset=utf-8')

            # Simple heartbeat ping
            return Response("OK\n", status=200, content_type='text/plain')

        # 2. Handle POST requests
        table = (kwargs.get('table') or '').upper()

        if table == 'ATTLOG':
            raw_body = request.httprequest.data.decode('utf-8', errors='ignore')
            _logger.info("ADMS: Received ATTLOG payload from %s (%d bytes)", sn, len(raw_body))
            count = self._process_attlog(device, raw_body)
            return Response(f"OK: {count}\n", status=200, content_type='text/plain')

        elif table == 'USERINFO':
            raw_body = request.httprequest.data.decode('utf-8', errors='ignore')
            _logger.info("ADMS: Received USERINFO payload from %s (%d bytes)", sn, len(raw_body))
            count = self._process_userinfo(device, raw_body)
            return Response(f"OK: {count}\n", status=200, content_type='text/plain')

        elif table in ('OPERLOG', 'BIODATA', 'FINGERTMP'):
            return Response("OK\n", status=200, content_type='text/plain')

        # Fallback for empty POST or generic status
        return Response("OK\n", status=200, content_type='text/plain')

    def _process_attlog(self, device, data_str):
        """Parse raw ATTLOG push lines and create zk.attendance.log records."""
        if not data_str:
            return 0
        LogModel = request.env['zk.attendance.log'].sudo()
        lines = data_str.strip().splitlines()
        created_logs = LogModel.browse()
        count = 0

        for line in lines:
            line = line.strip()
            if not line or line.lower().startswith('pin') or line.lower().startswith('user'):
                continue

            user_id_str = None
            time_str = None
            punch_time_dt = None
            punch_type = 'unknown'

            # Format A: Key-Value pairs separated by tabs or spaces (e.g. PIN=101\tTime=2026-11-09 10:00:00\tStatus=0)
            if '=' in line and ('pin=' in line.lower() or 'time=' in line.lower()):
                parts = line.replace('\t', ' ').split()
                kv = {}
                for part in parts:
                    if '=' in part:
                        k, v = part.split('=', 1)
                        kv[k.strip().lower()] = v.strip()
                user_id_str = kv.get('pin') or kv.get('userid')
                time_str = kv.get('time')
                status_str = kv.get('status') or kv.get('state') or '0'
                if status_str in ('0', '1', '2', '3', '4', '5', '255'):
                    punch_type = status_str

            # Format B: Tab or space delimited positional fields
            # Typical format: PIN \t Timestamp \t Status \t Verify \t WorkCode
            else:
                delimiter = '\t' if '\t' in line else None
                parts = [p.strip() for p in line.split(delimiter) if p.strip()] if delimiter else line.split()
                if len(parts) >= 2:
                    user_id_str = parts[0]
                    # Sometimes date and time are parts[1] and parts[2] if split by space
                    if len(parts) >= 3 and len(parts[1]) == 10 and len(parts[2]) in (5, 8) and ':' in parts[2]:
                        time_str = f"{parts[1]} {parts[2]}"
                        status_str = parts[3] if len(parts) > 3 else '0'
                    else:
                        time_str = parts[1]
                        status_str = parts[2] if len(parts) > 2 else '0'

                    if status_str in ('0', '1', '2', '3', '4', '5', '255'):
                        punch_type = status_str

            if not user_id_str or not time_str:
                continue

            # Parse punch timestamp
            for fmt in ('%Y-%m-%d %H:%M:%S', '%Y-%m-%d %H:%M', '%Y/%m/%d %H:%M:%S', '%Y-%m-%dT%H:%M:%S'):
                try:
                    punch_time_dt = datetime.strptime(time_str.split('.')[0], fmt)
                    break
                except ValueError:
                    continue

            if not punch_time_dt:
                _logger.warning("ADMS: Failed to parse timestamp '%s' in line: %s", time_str, line)
                continue

            # Check for existing punch record (deduplication)
            existing = LogModel.search([
                ('device_id', '=', device.id),
                ('device_user_id', '=', str(user_id_str)),
                ('punch_time', '=', punch_time_dt)
            ], limit=1)

            if not existing:
                log_rec = LogModel.create({
                    'device_id': device.id,
                    'device_user_id': str(user_id_str),
                    'punch_time': punch_time_dt,
                    'punch_type': punch_type,
                    'state': 'draft',
                })
                created_logs |= log_rec
                count += 1

        # Automatically process into hr.attendance immediately
        if created_logs:
            try:
                created_logs.action_process_log()
            except Exception as e:
                _logger.error("ADMS: Error during action_process_log: %s", str(e))

        return count

    def _process_userinfo(self, device, data_str):
        """Parse raw USERINFO push lines and update zk.device.user records."""
        if not data_str:
            return 0
        DeviceUserModel = request.env['zk.device.user'].sudo()
        EmployeeModel = request.env['hr.employee'].sudo()
        lines = data_str.strip().splitlines()
        count = 0

        for line in lines:
            line = line.strip()
            if not line or line.lower().startswith('pin') or line.lower().startswith('user'):
                continue

            uid_str = None
            name_str = None
            card_str = ''
            privilege_str = '0'

            if '=' in line and 'pin=' in line.lower():
                parts = line.replace('\t', ' ').split()
                kv = {}
                for part in parts:
                    if '=' in part:
                        k, v = part.split('=', 1)
                        kv[k.strip().lower()] = v.strip()
                uid_str = kv.get('pin')
                name_str = kv.get('name')
                card_str = kv.get('card') or ''
                privilege_str = kv.get('pri') or '0'
            else:
                parts = [p.strip() for p in line.split('\t')]
                if len(parts) >= 1:
                    uid_str = parts[0]
                    name_str = parts[1] if len(parts) > 1 else ''
                    privilege_str = parts[2] if len(parts) > 2 else '0'
                    card_str = parts[4] if len(parts) > 4 else ''

            if not uid_str:
                continue

            # Link with employee
            emp = EmployeeModel.search([
                '|', ('zk_user_id', '=', str(uid_str)), ('barcode', '=', str(uid_str))
            ], limit=1)

            dev_user = DeviceUserModel.search([
                ('device_id', '=', device.id),
                ('device_user_id', '=', str(uid_str))
            ], limit=1)

            vals = {
                'device_id': device.id,
                'device_user_id': str(uid_str),
                'name': name_str or (emp.name if emp else f"User {uid_str}"),
                'card_number': card_str,
                'privilege': privilege_str if privilege_str in ('0', '2', '6', '14') else '0',
                'employee_id': emp.id if emp else False,
            }

            if dev_user:
                dev_user.write(vals)
            else:
                DeviceUserModel.create(vals)
            count += 1

        return count

    @http.route(['/iclock/getrequest'], type='http', auth='public', methods=['GET'], csrf=False, save_session=False)
    def iclock_getrequest(self, **kwargs):
        """Device polls for pending commands from server."""
        sn = kwargs.get('SN') or kwargs.get('sn')
        if sn:
            self._get_device(sn)
        return Response("OK\n", status=200, content_type='text/plain')

    @http.route(['/iclock/devicecmd'], type='http', auth='public', methods=['POST'], csrf=False, save_session=False)
    def iclock_devicecmd(self, **kwargs):
        """Device delivers result of executed command."""
        return Response("OK\n", status=200, content_type='text/plain')

    @http.route(['/iclock/registry'], type='http', auth='public', methods=['POST'], csrf=False, save_session=False)
    def iclock_registry(self, **kwargs):
        """Device registry handshake."""
        sn = kwargs.get('SN') or kwargs.get('sn')
        if sn:
            self._get_device(sn)
        return Response("OK\n", status=200, content_type='text/plain')

    @http.route(['/iclock/push'], type='http', auth='public', methods=['GET'], csrf=False, save_session=False)
    def iclock_push(self, **kwargs):
        """ADMS protocol version query."""
        return Response("ServerVersion=3.0.1\n", status=200, content_type='text/plain')

