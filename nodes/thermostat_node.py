import time
from datetime import datetime, timezone, timedelta
import pytz

from .base import LOGGER, BaseNode, get_current_timestamp, is_uom151_supported, apply_driver_names


def _get_param(command, param_name, default=None):
    if not isinstance(command, dict):
        return default
    p_lower = str(param_name).lower()
    query = command.get("query")
    if isinstance(query, dict):
        for k, v in query.items():
            if k == "uom":
                continue
            k_lower = k.lower()
            base_key = k_lower.split('.')[0]
            if base_key == p_lower:
                return v
            if p_lower == "temp" and "temp" in base_key:
                return v
            if p_lower == "hold" and base_key in ("hold", "holdmins", "mins", "duration"):
                return v
        # When command parameter id in nodedefs.xml is empty (id=""), PG3 passes query keys like '' or '.uom17'
        if "" in query:
            return query[""]
        for k, v in query.items():
            if k == "uom":
                continue
            if k.startswith(".uom"):
                return v

    for k, v in command.items():
        if k in ("address", "cmd", "uom", "query", "value"):
            continue
        k_lower = k.lower()
        base_key = k_lower.split('.')[0]
        if base_key == p_lower:
            return v
        if p_lower == "temp" and "temp" in base_key:
            return v
        if p_lower == "hold" and base_key in ("hold", "holdmins", "mins", "duration"):
            return v
        if k.startswith(".uom"):
            return v

    if "" in command:
        return command[""]
    # Single-parameter commands (like SET_PERM_HOLD with id="") deliver their parameter in command['value']
    if p_lower == "temp" and "value" in command and command["value"] is not None:
        if str(command.get("uom")) != "25" and command.get("cmd") != "CLIMD":
            return command["value"]
    return default


class ThermostatNode(BaseNode):
    id = 'thermostatf'

    drivers = [
        {'driver': 'ST', 'value': 0, 'uom': 17, 'name': 'Current Temperature'},
        {'driver': 'CLISPH', 'value': 0, 'uom': 17, 'name': 'Heat Setpoint'},
        {'driver': 'CLIMD', 'value': 1, 'uom': 25, 'name': 'Mode'},
        {'driver': 'CLIHCS', 'value': 0, 'uom': 25, 'name': 'Heat State'},
        {'driver': 'GV0', 'value': 0, 'uom': 33, 'name': 'Daily Energy'},
        {'driver': 'GV1', 'value': 0, 'uom': 33, 'name': 'Last 7 Days Energy'},
        {'driver': 'GV2', 'value': 0, 'uom': 33, 'name': 'Monthly Energy'},
        {'driver': 'GV3', 'value': 0, 'uom': 33, 'name': 'Yearly Energy'},
        {'driver': 'GV4', 'value': 0, 'uom': 45, 'name': 'Hold Time'},
        {'driver': 'GV5', 'value': 1, 'uom': 2, 'name': 'Online'},
        {'driver': 'TIME', 'value': 0, 'uom': 151, 'name': 'Last Update'}
    ]

    def __init__(self, polyglot, primary, address, name, controller=None, temp_uom=None, time_uom=None):
        if controller is None and hasattr(polyglot, 'poly'):
            controller = polyglot
            polyglot = polyglot.poly
        super(ThermostatNode, self).__init__(polyglot, primary, address, name)
        self.controller = controller
        self.start_time = int(time.time())

        if temp_uom is not None and isinstance(temp_uom, (int, str)):
            try:
                self.temp_uom = int(temp_uom)
            except (ValueError, TypeError):
                self.temp_uom = 17
        elif controller and hasattr(controller, 'temp_uom'):
            val = getattr(controller, 'temp_uom', None)
            if isinstance(val, (int, str)):
                try:
                    self.temp_uom = int(val)
                except (ValueError, TypeError):
                    self.temp_uom = 17
            else:
                self.temp_uom = 17
        else:
            self.temp_uom = 17

        if time_uom is not None and isinstance(time_uom, (int, str)):
            try:
                self.time_uom = int(time_uom)
            except (ValueError, TypeError):
                self.time_uom = 151 if is_uom151_supported(polyglot) else 58
        elif controller and hasattr(controller, 'time_uom'):
            val = getattr(controller, 'time_uom', None)
            if isinstance(val, (int, str)):
                try:
                    self.time_uom = int(val)
                except (ValueError, TypeError):
                    self.time_uom = 151 if is_uom151_supported(polyglot) else 58
            else:
                self.time_uom = 151 if is_uom151_supported(polyglot) else 58
        else:
            self.time_uom = 151 if is_uom151_supported(polyglot) else 58

        if self.temp_uom == 4 and getattr(self, 'id', None) in ('thermostatf', 'thermostat_f', 'THERMOSTAT_F', 'thermostatF'):
            self.id = 'thermostatc'
            self.drivers = [
                {'driver': 'ST', 'value': 0, 'uom': 4, 'name': 'Current Temperature'},
                {'driver': 'CLISPH', 'value': 0, 'uom': 4, 'name': 'Heat Setpoint'},
                {'driver': 'CLIMD', 'value': 1, 'uom': 25, 'name': 'Mode'},
                {'driver': 'CLIHCS', 'value': 0, 'uom': 25, 'name': 'Heat State'},
                {'driver': 'GV0', 'value': 0, 'uom': 33, 'name': 'Daily Energy'},
                {'driver': 'GV1', 'value': 0, 'uom': 33, 'name': 'Last 7 Days Energy'},
                {'driver': 'GV2', 'value': 0, 'uom': 33, 'name': 'Monthly Energy'},
                {'driver': 'GV3', 'value': 0, 'uom': 33, 'name': 'Yearly Energy'},
                {'driver': 'GV4', 'value': 0, 'uom': 45, 'name': 'Hold Time'},
                {'driver': 'GV5', 'value': 1, 'uom': 2, 'name': 'Online'},
                {'driver': 'TIME', 'value': 0, 'uom': self.time_uom, 'name': 'Last Update' if self.time_uom == 151 else 'Time since node started'}
            ]
        else:
            for drv in self.drivers:
                if isinstance(drv, dict) and drv.get('driver') == 'TIME':
                    drv['uom'] = self.time_uom

        use_dyn = None
        if self.controller and hasattr(self.controller, '_is_dynamic_profile_supported'):
            use_dyn = self.controller._is_dynamic_profile_supported()
        apply_driver_names(self, use_dynamic=use_dyn, time_uom=self.time_uom, temp_unit="C" if self.temp_uom == 4 else "F")

    def get_current_time(self) -> int:
        """Return the current timestamp formatted for the target time_uom."""
        return get_current_timestamp(self.time_uom, getattr(self, 'start_time', None))

    def start(self):
        if not hasattr(self, 'start_time') or not self.start_time:
            self.start_time = int(time.time())
        self.update_info()
        self.update_energy()

    def update_info(self, stat=None):
        nuheat_client = getattr(self.controller, 'NuHeat', None)
        if nuheat_client is None:
            LOGGER.error("NuHeat client not available on controller")
            self.setDriver('GV5', 0, uom=2)
            return False

        if stat is None:
            try:
                stat = nuheat_client.get_thermostat(self.address)
            except Exception as e:
                LOGGER.error(f"Error retrieving thermostat {self.address}: {e}")
                self.setDriver('GV5', 0, uom=2)
                return False

        if isinstance(stat, list):
            found = None
            for s in stat:
                if str(s.get('serialNumber')) == str(self.address):
                    found = s
                    break
            stat = found

        if stat is not None and isinstance(stat, dict) and ('currentTemperature' in stat or 'currentTemp' in stat):
            raw_cur = stat.get('currentTemperature', 0)
            raw_sp = stat.get('setPointTemperature', stat.get('setPointTemp', 0))

            if self.temp_uom == 17:
                clitemp = nuheat_client.nuheat_celsius_to_fahrenheit(raw_cur)
                clisph = nuheat_client.nuheat_celsius_to_fahrenheit(raw_sp)
            else:
                clitemp = nuheat_client.nuheat_celsius_to_normal(raw_cur)
                clisph = nuheat_client.nuheat_celsius_to_normal(raw_sp)

            clihcs = 1 if stat.get('isHeating') else 0
            self.setDriver('ST', clitemp, uom=self.temp_uom)
            self.setDriver('CLIHCS', clihcs, uom=25)

            mode_val = stat.get('mode', stat.get('operatingMode', 1))
            hold_until = stat.get('holdUntil') or stat.get('holdSetPointDateTime')

            if mode_val == 1:
                # Auto (Follow Schedule)
                self.setDriver('CLIMD', 1, uom=25)
                self.setDriver('CLISPH', clisph, uom=self.temp_uom)
                self.setDriver('GV4', 0, uom=45)
            elif mode_val == 2:
                # Temporary Hold
                self.setDriver('CLIMD', 2, uom=25)
                self.setDriver('CLISPH', clisph, uom=self.temp_uom)
                hold_end_ts = None
                if hold_until:
                    try:
                        clean_str = str(hold_until).replace('Z', '+00:00')
                        target_dt = datetime.fromisoformat(clean_str)
                        hold_end_ts = int(target_dt.timestamp())
                    except Exception as e:
                        LOGGER.warning(f"Could not parse holdUntil '{hold_until}': {e}")
                if hold_end_ts is not None and hold_end_ts > 0:
                    now_ts = int(time.time())
                    remaining_mins = max(0, round((hold_end_ts - now_ts) / 60))
                    self.setDriver('GV4', remaining_mins, uom=45)
                else:
                    self.setDriver('GV4', 0, uom=45)
            else:
                # 3 = Permanent Hold (Manual) - hold duration is permanent
                self.setDriver('CLIMD', 3, uom=25)
                self.setDriver('CLISPH', clisph, uom=self.temp_uom)
                self.setDriver('GV4', 0, uom=45)

            online_val = 1 if stat.get('online', True) else 0
            self.setDriver('GV5', online_val, uom=2)

            self.setDriver('TIME', self.get_current_time(), uom=self.time_uom)
            return True
        else:
            LOGGER.error(f"Thermostat {self.address} not available or returned None")
            self.setDriver('GV5', 0, uom=2)
            return False

    def update_energy(self, force: bool = False):
        nuheat_client = getattr(self.controller, 'NuHeat', None)
        if nuheat_client is None:
            LOGGER.error("NuHeat client not available on controller")
            return False

        tz_name = getattr(self.controller, 'tz', 'America/New_York')
        try:
            now = datetime.now(pytz.timezone(tz_name))
        except Exception:
            now = datetime.now(pytz.timezone('America/New_York'))

        date_str = now.strftime('%Y-%m-%d')
        year_str = str(now.year)
        month_num = now.month

        LOGGER.info(
            f"Retrieving energy data for thermostat {self.address} ({self.name}): "
            f"Date={date_str}, Month={month_num}, Year={year_str} (tz={tz_name})"
        )

        has_valid_energy = False
        summary_parts = []

        # Daily Energy (GV0)
        try:
            day_used = nuheat_client.get_energy_log_day(self.address, date_str)
        except Exception as e:
            LOGGER.error(f"Error retrieving daily energy for {self.address}: {e}")
            day_used = None

        if getattr(nuheat_client, 'auth_error', False) is True:
            self.setDriver('GV5', 0, uom=2)
            return False

        if day_used is not None and isinstance(day_used, (list, tuple)) and len(day_used) > 1:
            day_val = day_used[1]
            self.setDriver('GV0', day_val, uom=33)
            has_valid_energy = True
            summary_parts.append(f"Daily (GV0): {day_val} kWh")

        # Last 7 Days Energy (GV1)
        try:
            week_used = nuheat_client.get_energy_log_week(self.address, date_str)
        except Exception as e:
            LOGGER.error(f"Error retrieving weekly energy for {self.address}: {e}")
            week_used = None

        if getattr(nuheat_client, 'auth_error', False) is True:
            self.setDriver('GV5', 0, uom=2)
            return False

        if week_used is not None and isinstance(week_used, (list, tuple)) and len(week_used) > 1:
            week_val = week_used[1]
            self.setDriver('GV1', week_val, uom=33)
            has_valid_energy = True
            summary_parts.append(f"7-Day (GV1): {week_val} kWh")

        # Monthly Energy (GV2)
        try:
            month_used = nuheat_client.get_energy_log_month(self.address, year_str, month_num, force=force)
        except Exception as e:
            LOGGER.error(f"Error retrieving monthly energy for {self.address}: {e}")
            month_used = None

        if getattr(nuheat_client, 'auth_error', False) is True:
            self.setDriver('GV5', 0, uom=2)
            return False

        if month_used is not None and isinstance(month_used, (list, tuple)) and len(month_used) > 1:
            month_val = month_used[1]
            self.setDriver('GV2', month_val, uom=33)
            has_valid_energy = True
            summary_parts.append(f"Monthly (GV2): {month_val} kWh")

        # Yearly Energy (GV3)
        try:
            year_used = nuheat_client.get_energy_log_year(self.address, year_str, force=force)
        except Exception as e:
            LOGGER.error(f"Error retrieving yearly energy for {self.address}: {e}")
            year_used = None

        if year_used is not None and isinstance(year_used, (list, tuple)) and len(year_used) > 1:
            year_val = year_used[1]
            self.setDriver('GV3', year_val, uom=33)
            has_valid_energy = True
            summary_parts.append(f"Yearly (GV3): {year_val} kWh")

        if has_valid_energy:
            self.setDriver('TIME', self.get_current_time(), uom=self.time_uom)
            LOGGER.info(
                f"Thermostat {self.address} ({self.name}) Energy Updated -> " + ", ".join(summary_parts)
            )
            return True
        else:
            LOGGER.warning(
                f"Thermostat {self.address} ({self.name}) No energy data received or all energy endpoints returned None"
            )
            return False

    def force_update(self, command=None):
        LOGGER.info(f"Updating thermostat {self.address} ({self.name})...")
        self.update_info()
        self.update_energy(force=True)
        self.reportDrivers()

    def set_auto(self, command=None):
        """Set thermostat to Auto mode (Follow Schedule). Takes no parameters."""
        LOGGER.info(f"ThermostatNode.set_auto called for {self.address}")
        nuheat_client = getattr(self.controller, 'NuHeat', None)
        if nuheat_client is None:
            LOGGER.error("NuHeat client not available on controller")
            return False

        ok = nuheat_client.set_mode_auto(self.address)
        if ok:
            self.setDriver('CLIMD', 1, uom=25)
            self.setDriver('GV4', 0, uom=45)
            self.setDriver('TIME', self.get_current_time(), uom=self.time_uom)
            return True
        else:
            LOGGER.error(f"set_mode_auto failed for {self.address}")
            if getattr(nuheat_client, 'auth_error', False) is True:
                self.setDriver('GV5', 0, uom=2)
            return False

    def set_permanent_hold(self, command=None):
        """Set thermostat to Permanent Hold (Manual). Takes target temperature."""
        LOGGER.info(f"ThermostatNode.set_permanent_hold called for {self.address} with {command}")
        nuheat_client = getattr(self.controller, 'NuHeat', None)
        if nuheat_client is None:
            LOGGER.error("NuHeat client not available on controller")
            return False

        raw_temp = _get_param(command, "temp", command.get("value") if isinstance(command, dict) else None)
        if raw_temp is not None:
            try:
                temp = float(raw_temp)
            except (TypeError, ValueError):
                temp = 72 if self.temp_uom == 17 else 22
        else:
            curr_sp = self.getDriver('CLISPH')
            curr_val = curr_sp.get('value') if isinstance(curr_sp, dict) else None
            try:
                temp = float(curr_val) if curr_val not in (None, 97, '97', -1, '-1', 0, '0') else (72 if self.temp_uom == 17 else 22)
            except (TypeError, ValueError):
                temp = 72 if self.temp_uom == 17 else 22

        if self.temp_uom == 17:
            new_setpoint = nuheat_client.nuheat_fahrenheit_to_celsius_json(temp)
        else:
            new_setpoint = nuheat_client.nuheat_celsius_to_json(temp)

        ok = nuheat_client.set_mode_manual(self.address, new_setpoint)
        if ok:
            self.setDriver('CLIMD', 3, uom=25)
            self.setDriver('CLISPH', temp, uom=self.temp_uom)
            self.setDriver('GV4', 0, uom=45)
            self.setDriver('TIME', self.get_current_time(), uom=self.time_uom)
            return True
        else:
            LOGGER.error(f"set_mode_manual failed for {self.address}")
            if getattr(nuheat_client, 'auth_error', False) is True:
                self.setDriver('GV5', 0, uom=2)
            return False

    def set_hold(self, command=None):
        """Set thermostat to Temporary Hold. Takes target temperature and hold duration in minutes."""
        LOGGER.info(f"ThermostatNode.set_hold called for {self.address} with {command}")
        nuheat_client = getattr(self.controller, 'NuHeat', None)
        if nuheat_client is None:
            LOGGER.error("NuHeat client not available on controller")
            return False

        raw_temp = _get_param(command, "temp", command.get("value") if isinstance(command, dict) else None)
        raw_hold = _get_param(command, "hold")

        if raw_temp is not None:
            try:
                temp = float(raw_temp)
            except (TypeError, ValueError):
                temp = 72 if self.temp_uom == 17 else 22
        else:
            curr_sp = self.getDriver('CLISPH')
            curr_val = curr_sp.get('value') if isinstance(curr_sp, dict) else None
            try:
                temp = float(curr_val) if curr_val not in (None, 97, '97', -1, '-1', 0, '0') else (72 if self.temp_uom == 17 else 22)
            except (TypeError, ValueError):
                temp = 72 if self.temp_uom == 17 else 22

        try:
            hold_val = int(raw_hold) if raw_hold is not None else 60
        except (TypeError, ValueError):
            hold_val = 60

        now_utc = datetime.now(timezone.utc)
        if hold_val > 100000:
            stop_utc = datetime.fromtimestamp(hold_val, timezone.utc)
            hold_mins = max(0, round((stop_utc.timestamp() - now_utc.timestamp()) / 60))
        else:
            if hold_val <= 0:
                hold_val = 60
            stop_utc = now_utc + timedelta(minutes=hold_val)
            hold_mins = hold_val

        hold_until_str = stop_utc.strftime('%Y-%m-%dT%H:%M:%SZ')

        if self.temp_uom == 17:
            new_setpoint = nuheat_client.nuheat_fahrenheit_to_celsius_json(temp)
        else:
            new_setpoint = nuheat_client.nuheat_celsius_to_json(temp)

        ok = nuheat_client.set_mode_hold(self.address, new_setpoint, hold_until=hold_until_str)
        if ok:
            self.setDriver('CLIMD', 2, uom=25)
            self.setDriver('CLISPH', temp, uom=self.temp_uom)
            self.setDriver('GV4', hold_mins, uom=45)
            self.setDriver('TIME', self.get_current_time(), uom=self.time_uom)
            return True
        else:
            LOGGER.error(f"set_mode_hold failed for {self.address}")
            if getattr(nuheat_client, 'auth_error', False) is True:
                self.setDriver('GV5', 0, uom=2)
            return False

    commands = {
        'UPDATE': force_update,
        'SETAUTO': set_auto,
        'SETHOLD': set_hold,
        'SETPERMHOLD': set_permanent_hold,
        # Backwards compatibility for ISY programs and earlier profiles
        'SET_AUTO': set_auto,
        'SET_HOLD': set_hold,
        'SET_PERM_HOLD': set_permanent_hold,
    }


class ThermostatNode_F(ThermostatNode):
    id = 'thermostatf'
    drivers = [
        {'driver': 'ST', 'value': 0, 'uom': 17, 'name': 'Current Temperature'},
        {'driver': 'CLISPH', 'value': 0, 'uom': 17, 'name': 'Heat Setpoint'},
        {'driver': 'CLIMD', 'value': 1, 'uom': 25, 'name': 'Mode'},
        {'driver': 'CLIHCS', 'value': 0, 'uom': 25, 'name': 'Heat State'},
        {'driver': 'GV0', 'value': 0, 'uom': 33, 'name': 'Daily Energy'},
        {'driver': 'GV1', 'value': 0, 'uom': 33, 'name': 'Last 7 Days Energy'},
        {'driver': 'GV2', 'value': 0, 'uom': 33, 'name': 'Monthly Energy'},
        {'driver': 'GV3', 'value': 0, 'uom': 33, 'name': 'Yearly Energy'},
        {'driver': 'GV4', 'value': 0, 'uom': 45, 'name': 'Hold Time'},
        {'driver': 'GV5', 'value': 1, 'uom': 2, 'name': 'Online'},
        {'driver': 'TIME', 'value': 0, 'uom': 151, 'name': 'Last Update'}
    ]

    def __init__(self, polyglot, primary, address, name, controller=None, temp_uom=17, time_uom=None):
        super(ThermostatNode_F, self).__init__(polyglot, primary, address, name, controller=controller, temp_uom=17, time_uom=time_uom)


class ThermostatNode_C(ThermostatNode):
    id = 'thermostatc'
    drivers = [
        {'driver': 'ST', 'value': 0, 'uom': 4, 'name': 'Current Temperature'},
        {'driver': 'CLISPH', 'value': 0, 'uom': 4, 'name': 'Heat Setpoint'},
        {'driver': 'CLIMD', 'value': 1, 'uom': 25, 'name': 'Mode'},
        {'driver': 'CLIHCS', 'value': 0, 'uom': 25, 'name': 'Heat State'},
        {'driver': 'GV0', 'value': 0, 'uom': 33, 'name': 'Daily Energy'},
        {'driver': 'GV1', 'value': 0, 'uom': 33, 'name': 'Last 7 Days Energy'},
        {'driver': 'GV2', 'value': 0, 'uom': 33, 'name': 'Monthly Energy'},
        {'driver': 'GV3', 'value': 0, 'uom': 33, 'name': 'Yearly Energy'},
        {'driver': 'GV4', 'value': 0, 'uom': 45, 'name': 'Hold Time'},
        {'driver': 'GV5', 'value': 1, 'uom': 2, 'name': 'Online'},
        {'driver': 'TIME', 'value': 0, 'uom': 151, 'name': 'Last Update'}
    ]

    def __init__(self, polyglot, primary, address, name, controller=None, temp_uom=4, time_uom=None):
        super(ThermostatNode_C, self).__init__(polyglot, primary, address, name, controller=controller, temp_uom=4, time_uom=time_uom)

