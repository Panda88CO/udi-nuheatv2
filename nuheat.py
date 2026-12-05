import json
import sys
import time
from datetime import datetime
import requests
import threading

from nodes.base import LOGGER, BaseNode, get_current_timestamp, is_uom151_supported, is_dynamic_profile_supported, apply_driver_names, register_profile_builder

VERSION = "2.2.26"

try:
    import udi_interface
    Custom = udi_interface.Custom
    OAuth = udi_interface.OAuth

except ImportError:

    class Custom:
        def __init__(self, *args, **kwargs):
            self._data = {}
        def load(self, data):
            self._data = data or {}
        def get(self, key, default=None):
            return self._data.get(key, default)
        def __getitem__(self, item):
            return self._data[item]
        def __setitem__(self, key, value):
            self._data[key] = value
        def __contains__(self, item):
            return item in self._data

    class OAuth:
        def __init__(self, *args, **kwargs):
            self._oauthConfig = {}
            self._oauthConfigOverride = {}
            self._oauthConfigInitialized = False
        def getAccessToken(self):
            return None
        def customNsHandler(self, key, data):
            if key == 'oauth':
                if isinstance(data, dict):
                    self._oauthConfig.update(data)
                self._oauthConfig.update(self._oauthConfigOverride)
                self._oauthConfigInitialized = True
        def updateOauthSettings(self, update):
            self._oauthConfigOverride = update or {}
            self._oauthConfig.update(self._oauthConfigOverride)
        def oauthHandler(self, token):
            pass

from nodes import ThermostatNode
from nodes import ThermostatNode_F
from nodes import ThermostatNode_C
from nodes import EnergyLogDayNode
from nodes import EnergyLogWeekNode
from nodes import EnergyLogYearNode
from nuheat import NuHeat

def _build_profile_definition(temp_unit: str = "F", time_uom: int = 151) -> dict:
    """Build the dynamic JSON profile definition for PG3/PG3x.

    Dynamic profile includes all editors and nodedefs mirroring editors.xml and nodedefs.xml,
    with TIMESTAMP editor dynamically assigned time_uom (151 for modern IoX, 58 for ISY-994).
    When time_uom is not 151, TIME property is labeled as 'Time since node started'.
    """
    time_label = "Last Update" if int(time_uom) == 151 else "Time since node started"
    editors = [
        {
            "id": "ONLINE",
            "ranges": [
                {"uom": "2", "subset": "0,1", "names": {"0": "Offline", "1": "Online"}}
            ],
        },
        {
            "id": "CLIHCS",
            "ranges": [
                {"uom": "25", "subset": "0,1", "names": {"0": "Idle", "1": "Heating"}}
            ],
        },
        {
            "id": "MODESEL",
            "ranges": [
                {
                    "uom": "25",
                    "subset": "1,2,3",
                    "names": {
                        "1": "Auto",
                        "2": "Hold",
                        "3": "Permanent Hold",
                    },
                }
            ],
        },
        {
            "id": "TEMPF",
            "ranges": [
                {"uom": "17", "min": 41, "max": 104, "prec": 0}
            ],
        },
        {
            "id": "TEMPFINPUT",
            "ranges": [
                {"uom": "17", "min": 41, "max": 104, "prec": 0, "step": 1}
            ],
        },
        {
            "id": "TEMPC",
            "ranges": [
                {"uom": "4", "min": 5, "max": 40, "prec": 0}
            ],
        },
        {
            "id": "TEMPCINPUT",
            "ranges": [
                {"uom": "4", "min": 5, "max": 40, "prec": 0, "step": 1}
            ],
        },
        {
            "id": "HOLDMINS",
            "ranges": [
                {"uom": "45", "min": 0, "max": 1440, "prec": 0, "step": 1}
            ],
        },
        {
            "id": "TPW",
            "ranges": [
                {"uom": "33", "min": 0, "max": 100000, "prec": 2}
            ],
        },
        {
            "id": "TIMESTAMP",
            "ranges": [
                {"uom": str(time_uom), "min": 0, "max": 2147483647, "prec": 0}
            ],
        },
    ]

    nodedefs = [
        {
            "id": "controller",
            "name": "NuHeat Signature Controller",
            "icon": "Thermostat",
            "properties": [
                {"id": "ST", "name": "NodeServer Online", "editor": "ONLINE"},
                {"id": "TIME", "name": time_label, "editor": "TIMESTAMP"},
            ],
            "cmds": {
                "accepts": [
                    {"id": "UPDATE", "name": "Update"},
                ],
                "sends": [
                    {"id": "DON"},
                    {"id": "DOF"},
                ],
            },
            "links": {"ctl": [], "rsp": []},
        },
        {
            "id": "thermostatf",
            "name": "Thermostat Node (Fahrenheit)",
            "icon": "Thermostat",
            "properties": [
                {"id": "ST", "name": "Current Temperature", "editor": "TEMPF"},
                {"id": "CLISPH", "name": "Heat Setpoint", "editor": "TEMPF"},
                {"id": "CLIMD", "name": "Mode", "editor": "MODESEL"},
                {"id": "CLIHCS", "name": "Heat State", "editor": "CLIHCS"},
                {"id": "GV0", "name": "Daily Energy", "editor": "TPW"},
                {"id": "GV1", "name": "Last 7 Days Energy", "editor": "TPW"},
                {"id": "GV2", "name": "Monthly Energy", "editor": "TPW"},
                {"id": "GV3", "name": "Yearly Energy", "editor": "TPW"},
                {"id": "GV4", "name": "Hold Time", "editor": "HOLDMINS"},
                {"id": "GV5", "name": "Online", "editor": "ONLINE"},
                {"id": "TIME", "name": time_label, "editor": "TIMESTAMP"},
            ],
            "cmds": {
                "accepts": [
                    {"id": "UPDATE", "name": "Force Update"},
                    {"id": "SETAUTO", "name": "Set Auto"},
                    {
                        "id": "SETHOLD",
                        "name": "Set Hold",
                        "parameters": [
                            {"id": "TEMPHOLDF", "name": "Temperature", "editor": "TEMPFINPUT", "init": "CLISPH"},
                            {"id": "HOLD", "name": "Hold Minutes", "editor": "HOLDMINS", "init": "GV4"},
                        ],
                    },
                    {
                        "id": "SETPERMHOLD",
                        "name": "Set Permanent Hold",
                        "parameters": [
                            {"id": "", "name": "Temperature", "editor": "TEMPFINPUT", "init": "CLISPH"},
                        ],
                    },
                ],
                "sends": [],
            },
            "links": {"ctl": [], "rsp": []},
        },
        {
            "id": "thermostatc",
            "name": "Thermostat Node (Celsius)",
            "icon": "Thermostat",
            "properties": [
                {"id": "ST", "name": "Current Temperature", "editor": "TEMPC"},
                {"id": "CLISPH", "name": "Heat Setpoint", "editor": "TEMPC"},
                {"id": "CLIMD", "name": "Mode", "editor": "MODESEL"},
                {"id": "CLIHCS", "name": "Heat State", "editor": "CLIHCS"},
                {"id": "GV0", "name": "Daily Energy", "editor": "TPW"},
                {"id": "GV1", "name": "Last 7 Days Energy", "editor": "TPW"},
                {"id": "GV2", "name": "Monthly Energy", "editor": "TPW"},
                {"id": "GV3", "name": "Yearly Energy", "editor": "TPW"},
                {"id": "GV4", "name": "Hold Time", "editor": "HOLDMINS"},
                {"id": "GV5", "name": "Online", "editor": "ONLINE"},
                {"id": "TIME", "name": time_label, "editor": "TIMESTAMP"},
            ],
            "cmds": {
                "accepts": [
                    {"id": "UPDATE", "name": "Force Update"},
                    {"id": "SETAUTO", "name": "Set Auto"},
                    {
                        "id": "SETHOLD",
                        "name": "Set Hold",
                        "parameters": [
                            {"id": "TEMPHOLDC", "name": "Temperature", "editor": "TEMPCINPUT", "init": "CLISPH"},
                            {"id": "HOLD", "name": "Hold Minutes", "editor": "HOLDMINS", "init": "GV4"},
                        ],
                    },
                    {
                        "id": "SETPERMHOLD",
                        "name": "Set Permanent Hold",
                        "parameters": [
                            {"id": "", "name": "Temperature", "editor": "TEMPCINPUT", "init": "CLISPH"},
                        ],
                    },
                ],
                "sends": [],
            },
            "links": {"ctl": [], "rsp": []},
        },
    ]

    return {
        "version": VERSION,
        "delete": {
            "editors": ["*"],
            "nodedefs": ["*"],
            "linkdefs": ["*"],
        },
        "editors": editors,
        "nodedefs": nodedefs,
        "linkdefs": [],
    }

register_profile_builder(_build_profile_definition)


class Controller(BaseNode):
    id = 'controller'
    drivers = [
        {'driver': 'ST', 'value': 1, 'uom': 2, 'name': 'NodeServer Online'},
        {'driver': 'TIME', 'value': 0, 'uom': 151, 'name': 'Last Update'}
    ]

    def __init__(self, polyglot, primary='controller', address='controller', name='NuHeat'):
        super(Controller, self).__init__(polyglot, primary, address, name)
        self.poly = polyglot
        self.name = name
        self.customParams = Custom(polyglot, 'customparams')
        self.Notices = getattr(polyglot, 'Notices', {})
        self.oauth = OAuth(polyglot)
        # Pre-register NuHeat OAuth endpoints so they are never missing in udi_interface.OAuth
        oauth_defaults = {
            'name': 'Nuheat',
            'auth_endpoint': 'https://identity.mynuheat.com/connect/authorize',
            'token_endpoint': 'https://identity.mynuheat.com/connect/token',
            'scope': 'openapi openid profile offline_access',
            'addScope': True,
            'addRedirect': True
        }
        if hasattr(self.oauth, 'updateOauthSettings'):
            self.oauth.updateOauthSettings(oauth_defaults)

        self._auth_expired = False
        self._oauth_refresh_failed = False
        self._wrap_oauth_refresh()
        self.NuHeat = NuHeat(
            token_or_provider=self.get_access_token,
            on_auth_error=self._handle_auth_expired,
            on_auth_ok=self._handle_auth_restored,
        )
        self.temperature_scale = None
        self.temp_unit = "F"
        self.temp_uom = 17
        self.time_uom = self._determine_time_uom()
        apply_driver_names(self, use_dynamic=self._is_dynamic_profile_supported(), time_uom=self.time_uom, temp_unit=self.temp_unit)
        self.tz = "America/New_York"
        self.disco = 0
        self.start_time = int(time.time())

        self.client_id = None
        self.client_secret = None
        self.oauthReady = False
        self.hb_state = 0

        # Confirmation tracking
        self._confirmed_node_addresses = set()
        self._deleted_node_addresses = set()
        self._node_confirmed_events = {}
        self._node_deleted_events = {}
        self.temp_unit_ready = False

        # Thread synchronization flags
        self.customParam_done = False
        self.handleCustomParamsDone = False
        self.customNsDone = False
        self.customNsHandlerDone = False
        self.config_done = False
        self.configDone = False
        self.oauth_lock = threading.Lock()

        if hasattr(self.poly, 'addNode'):
            self.poly.addNode(self)

        # Subscribe to PG3 events if the interface supports event subscriptions
        if hasattr(self.poly, 'subscribe'):
            self.poly.subscribe(self.poly.START, self.start, address)
            self.poly.subscribe(self.poly.POLL, self.poll)
            self.poly.subscribe(self.poly.CUSTOMNS, self.customNsHandler)
            self.poly.subscribe(self.poly.OAUTH, self.oauthHandler)
            self.poly.subscribe(self.poly.CUSTOMPARAMS, self.customParamsHandler)
            if hasattr(self.poly, 'CONFIGDONE'):
                self.poly.subscribe(self.poly.CONFIGDONE, self.configDoneHandler)
            if hasattr(self.poly, 'ADDNODEDONE'):
                self.poly.subscribe(self.poly.ADDNODEDONE, self.node_done)
            if hasattr(self.poly, 'DELNODEDONE'):
                self.poly.subscribe(self.poly.DELNODEDONE, self.node_deleted)
            if hasattr(self.poly, 'STOP') and hasattr(self, 'stop'):
                self.poly.subscribe(self.poly.STOP, self.stop)
            self.poly.subscribe(self.poly.DISCOVER, self.discover)

    def node_done(self, node):
        address = getattr(node, "address", None)
        if address is None and isinstance(node, dict):
            address = node.get("address") or node.get("node")
        if address:
            self._confirmed_node_addresses.add(address)
            evt = self._node_confirmed_events.get(address)
            if evt:
                evt.set()
        LOGGER.debug(f"[node_done] Node {address or 'unknown'} is done")

    def node_deleted(self, node):
        address = getattr(node, "address", None)
        if address is None and isinstance(node, dict):
            address = node.get("address") or node.get("node")
        if address:
            self._deleted_node_addresses.add(address)
            self._confirmed_node_addresses.discard(address)
            evt = self._node_deleted_events.get(address)
            if evt:
                evt.set()
        LOGGER.debug(f"[node_deleted] Node {address or 'unknown'} deletion complete")

    def _wait_for_node_confirmed(self, address: str, timeout: float = 10.0) -> bool:
        """Block until PG3 sends ADDNODEDONE for *address*, or timeout expires."""
        if address in self._confirmed_node_addresses:
            LOGGER.debug(f"[_wait_for_node_confirmed] Node {address} already confirmed")
            return True

        if not hasattr(self.poly, 'subscribe') or not hasattr(self.poly, 'ADDNODEDONE'):
            return True

        evt = self._node_confirmed_events.setdefault(address, threading.Event())
        if address in self._confirmed_node_addresses:
            return True

        confirmed = evt.wait(timeout=timeout)
        if not confirmed:
            LOGGER.warning(f"[_wait_for_node_confirmed] Timeout waiting for PG3 to confirm node {address}")
        else:
            LOGGER.debug(f"[_wait_for_node_confirmed] PG3 confirmed node {address}")
        return confirmed

    def _wait_for_node_deleted(self, address: str, timeout: float = 5.0) -> bool:
        """Block until PG3 sends DELNODEDONE for *address*, or timeout expires."""
        if address in self._deleted_node_addresses:
            LOGGER.debug(f"[_wait_for_node_deleted] Node {address} already deleted")
            return True

        if not hasattr(self.poly, 'subscribe') or not hasattr(self.poly, 'DELNODEDONE'):
            return True

        evt = self._node_deleted_events.setdefault(address, threading.Event())
        if address in self._deleted_node_addresses:
            return True

        deleted = evt.wait(timeout=timeout)
        if not deleted:
            LOGGER.warning(f"[_wait_for_node_deleted] Timeout waiting for PG3 to confirm deletion of node {address}")
        else:
            LOGGER.debug(f"[_wait_for_node_deleted] PG3 confirmed node {address} deleted")
        return deleted

    def get_current_time(self) -> int:
        """Return the current timestamp formatted for the target time_uom."""
        return get_current_timestamp(self.time_uom, getattr(self, 'start_time', None))

    def _is_force_old_fw(self) -> bool:
        """Check if forceOldFW is enabled in customParams."""
        for key in ('forceOldFW', 'forceoldfw', 'FORCEOLDFW', 'force_old_fw', 'FORCE_OLD_FW',
                    'force_uom58', 'force_uom_58', 'FORCE_UOM58', 'force58',
                    'force_uom137', 'force_uom_137', 'FORCE_UOM137', 'force137'):
            if hasattr(self, 'customParams') and key in self.customParams and self.customParams[key]:
                val = str(self.customParams[key]).strip().lower()
                if val in ('true', '1', 'yes', 'on'):
                    return True

        if hasattr(self, 'customParams'):
            rawdata = getattr(self.customParams, '_rawdata', None)
            if isinstance(rawdata, dict):
                for k, v in rawdata.items():
                    kl = k.lower()
                    if kl in ('forceoldfw', 'force_old_fw', 'force_uom58', 'force_uom_58', 'force58',
                              'force_uom137', 'force_uom_137', 'force137') and v:
                        if str(v).strip().lower() in ('true', '1', 'yes', 'on'):
                            return True
        return False

    def _determine_time_uom(self) -> int:
        """Determine time UOM (151 or 58). Checks customParams for testing override, otherwise checks FW support."""
        raw_val = None
        for key in ('time_uom', 'TIME_UOM', 'timeUom'):
            if hasattr(self, 'customParams') and key in self.customParams and self.customParams[key]:
                raw_val = str(self.customParams[key]).strip()
                break

        if not raw_val and hasattr(self, 'customParams'):
            rawdata = getattr(self.customParams, '_rawdata', None)
            if isinstance(rawdata, dict):
                for k, v in rawdata.items():
                    if k.lower() in ('time_uom', 'timeuom') and v:
                        raw_val = str(v).strip()
                        break

        if raw_val in ('58', '137', '151'):
            LOGGER.info(f"Custom configuration time_uom override: {raw_val}")
            return int(raw_val)

        if self._is_force_old_fw():
            LOGGER.info("Custom configuration forceOldFW enabled: forcing UOM 58 (legacy ISY-994 behavior)")
            return 58

        return 151 if is_uom151_supported(self.poly) else 58

    def _is_dynamic_profile_supported(self) -> bool:
        """Check if ISY firmware supports dynamic JSON profile loading (IoX 5.8.0+ and not forceOldFW)."""
        if self._is_force_old_fw():
            return False
        return is_dynamic_profile_supported(self.poly)

    def _profiles_match(self, current_profile, expected_profile) -> bool:
        if not isinstance(current_profile, dict) or not isinstance(expected_profile, dict):
            return False
        return all(
            current_profile.get(k, []) == expected_profile.get(k, [])
            for k in ("editors", "nodedefs", "linkdefs")
        )

    def _publish_profile(self, wait_response: bool = False) -> None:
        """Publish dynamic JSON profile if supported (Approach A), or fall back to static profile files."""
        self.time_uom = self._determine_time_uom()
        apply_driver_names(self, use_dynamic=self._is_dynamic_profile_supported(), time_uom=self.time_uom, temp_unit=self.temp_unit)

        # 1. Firmware Check: If ISY firmware is old (< 5.8.0) or forceOldFW is enabled,
        # skip dynamic JSON profile generation and updateJsonProfile entirely,
        # using the default static profile instead.
        if not self._is_dynamic_profile_supported():
            LOGGER.info("[_publish_profile] ISY firmware is old (< 5.8.0) or forceOldFW enabled; using default static profile and skipping updateJsonProfile")
            if hasattr(self.poly, "updateProfile"):
                try:
                    self.poly.updateProfile()
                    if hasattr(self.poly, "Notices") and hasattr(self.poly.Notices, "delete"):
                        self.poly.Notices.delete("profile")
                except Exception as err:
                    LOGGER.error(f"Static profile update failed: {err}")
                    if hasattr(self.poly, "Notices") and hasattr(self.poly.Notices, "__setitem__"):
                        self.poly.Notices["profile"] = f"Profile update failed: {err}"
            elif hasattr(self.poly, "installprofile"):
                self.poly.installprofile()
            return  # <-- Exits here: updateJsonProfile is skipped!

        # 2. Modern Firmware (IoX 5.8.0+): Load dynamic profile via updateJsonProfile
        update_json_profile = getattr(self.poly, "updateJsonProfile", None)
        if not callable(update_json_profile):
            LOGGER.info("[_publish_profile] updateJsonProfile is unavailable, falling back to updateProfile")
            if hasattr(self.poly, "updateProfile"):
                try:
                    self.poly.updateProfile()
                    if hasattr(self.poly, "Notices") and hasattr(self.poly.Notices, "delete"):
                        self.poly.Notices.delete("profile")
                except Exception as err:
                    LOGGER.error(f"Static profile update failed: {err}")
                    if hasattr(self.poly, "Notices") and hasattr(self.poly.Notices, "__setitem__"):
                        self.poly.Notices["profile"] = f"Profile update failed: {err}"
            elif hasattr(self.poly, "installprofile"):
                self.poly.installprofile()
            return

        profile = _build_profile_definition(self.temp_unit, time_uom=self.time_uom)

        current_profile_getter = getattr(self.poly, "getJsonProfile", None)
        if callable(current_profile_getter):
            try:
                current_profile = current_profile_getter({"waitResponse": False})
                if self._profiles_match(current_profile, profile):
                    LOGGER.info("[_publish_profile] Profile already up to date, skipping publish")
                    return
            except TypeError:
                try:
                    current_profile = current_profile_getter()
                    if self._profiles_match(current_profile, profile):
                        LOGGER.info("[_publish_profile] Profile already up to date, skipping publish")
                        return
                except Exception as err:
                    LOGGER.warning(f"[_publish_profile] Unable to read existing profile: {err}")
            except Exception as err:
                LOGGER.warning(f"[_publish_profile] Unable to read existing profile: {err}")

        try:
            LOGGER.debug(f"[_publish_profile] Publishing dynamic profile: {json.dumps(profile, sort_keys=True, indent=2)}")
            update_json_profile(profile, {"waitResponse": wait_response})
            LOGGER.info(f"[_publish_profile] Dynamic JSON profile published successfully (time_uom={self.time_uom})")
            if hasattr(self.poly, "Notices") and hasattr(self.poly.Notices, "delete"):
                self.poly.Notices.delete("profile")
        except TypeError:
            update_json_profile(profile)
            LOGGER.info(f"[_publish_profile] Dynamic JSON profile published successfully (time_uom={self.time_uom})")
            if hasattr(self.poly, "Notices") and hasattr(self.poly.Notices, "delete"):
                self.poly.Notices.delete("profile")
        except Exception as err:
            LOGGER.error(f"[_publish_profile] Profile publish failed: {err}")
            if hasattr(self.poly, "Notices") and hasattr(self.poly.Notices, "__setitem__"):
                self.poly.Notices["profile"] = f"Dynamic profile publish failed: {err}"

    def update_profile(self, command=None) -> None:
        """Update ISY profile dynamically (Approach A) or via static files."""
        self._publish_profile(wait_response=True)

    def _determine_temp_unit(self) -> str:
        """Determine temperature scale ('F' or 'C') from customParams or NuHeat account API."""
        configured_unit = self.get_configured_temp_unit()
        if configured_unit:
            self.temp_unit = configured_unit
            self.temp_uom = 4 if configured_unit == 'C' else 17
            self.temp_unit_ready = True
        else:
            token = self.get_access_token()
            if token:
                try:
                    account_info = self.NuHeat.get_account()
                    if account_info:
                        self.temperature_scale = account_info.get('temperatureScale', 'Fahrenheit')
                        if str(self.temperature_scale).lower().startswith('c'):
                            self.temp_unit = "C"
                            self.temp_uom = 4
                        else:
                            self.temp_unit = "F"
                            self.temp_uom = 17
                        self.temp_unit_ready = True
                except Exception as e:
                    LOGGER.warning(f"Could not retrieve NuHeat account temperature scale: {e}")
            if not self.temp_unit_ready:
                self.temp_unit = "F"
                self.temp_uom = 17
                self.temp_unit_ready = True
        LOGGER.info(f"Temperature unit determined: {self.temp_unit} (UOM {self.temp_uom})")
        return self.temp_unit

    def _delete_notice(self, key: str) -> None:
        """Safely remove a PG3 notice by key."""
        if hasattr(self.Notices, 'delete'):
            try:
                self.Notices.delete(key)
            except Exception as exc:
                LOGGER.debug(f"Could not delete notice '{key}': {exc}")
        elif isinstance(self.Notices, dict):
            self.Notices.pop(key, None)

    def _is_oauth_token_expired(self) -> bool:
        """Check if the stored OAuth token expiry timestamp is already in the past."""
        oauth_tokens = getattr(self.oauth, '_oauthTokens', None)
        if oauth_tokens is None or not hasattr(oauth_tokens, 'get'):
            return False
        expiry_str = oauth_tokens.get('expiry')
        if not isinstance(expiry_str, str) or not expiry_str.strip():
            return False
        try:
            expiry_dt = datetime.fromisoformat(expiry_str.strip().replace('Z', '+00:00'))
            now_dt = datetime.now(expiry_dt.tzinfo) if expiry_dt.tzinfo else datetime.now()
            return expiry_dt <= now_dt
        except Exception:
            return False

    def _wrap_oauth_refresh(self) -> None:
        """Wrap OAuth._oAuthTokensRefresh to detect failed background refresh attempts."""
        orig_refresh = getattr(self.oauth, '_oAuthTokensRefresh', None)
        if not callable(orig_refresh) or getattr(orig_refresh, '_nuheat_wrapped', False) is True:
            return

        def wrapped_refresh(*args, **kwargs):
            oauth_tokens = getattr(self.oauth, '_oauthTokens', None)
            old_expiry = (
                oauth_tokens.get('expiry')
                if oauth_tokens is not None and hasattr(oauth_tokens, 'get')
                else None
            )
            try:
                return orig_refresh(*args, **kwargs)
            finally:
                new_tokens = getattr(self.oauth, '_oauthTokens', None)
                new_expiry = (
                    new_tokens.get('expiry')
                    if new_tokens is not None and hasattr(new_tokens, 'get')
                    else None
                )
                if not isinstance(new_expiry, str) or new_expiry == old_expiry or self._is_oauth_token_expired():
                    self._oauth_refresh_failed = True
                    if self.is_oauth_configured():
                        self._handle_auth_expired(
                            "NuHeat authentication has expired. Please click 'Authenticate' in the PG3 dashboard to re-link your NuHeat account."
                        )
                else:
                    self._oauth_refresh_failed = False

        wrapped_refresh._nuheat_wrapped = True
        self.oauth._oAuthTokensRefresh = wrapped_refresh

    def _set_all_nodes_offline(self) -> None:
        """Mark Controller (ST=0) and all thermostat nodes (GV5=0) Offline."""
        self.setDriver('ST', 0, uom=2)

        get_nodes = getattr(self.poly, 'getNodes', None)
        nodes = get_nodes() if callable(get_nodes) else getattr(self, 'nodes', {})

        # Restore persisted thermostat nodes from PG3 DB if not yet registered
        get_nodes_db = getattr(self.poly, 'getNodesFromDb', None)
        add_node = getattr(self.poly, 'addNode', getattr(self, 'addNode', None))
        if callable(get_nodes_db) and callable(add_node):
            try:
                db_nodes = get_nodes_db()
            except Exception as exc:
                LOGGER.debug(f"Could not query PG3 DB nodes: {exc}")
                db_nodes = None

            if isinstance(db_nodes, list):
                existing_addrs = (
                    set(nodes.keys())
                    if isinstance(nodes, dict)
                    else {getattr(n, 'address', None) for n in (nodes or [])}
                )
                for db_node in db_nodes:
                    if not isinstance(db_node, dict):
                        continue
                    addr = db_node.get('address')
                    node_def_id = str(db_node.get('nodeDefId') or db_node.get('id') or '').lower()
                    if not addr or addr == self.address or node_def_id not in ('thermostatf', 'thermostatc'):
                        continue
                    if addr in existing_addrs:
                        continue
                    name = db_node.get('name') or f"NuHeat {addr}"
                    t_uom = 4 if node_def_id == 'thermostatc' else 17
                    node_cls = ThermostatNode_C if node_def_id == 'thermostatc' else ThermostatNode_F
                    stat_node = node_cls(
                        self.poly,
                        addr,
                        addr,
                        name,
                        self,
                        temp_uom=t_uom,
                        time_uom=self.time_uom,
                    )
                    add_node(stat_node)
                    self._wait_for_node_confirmed(addr, timeout=5.0)
                    stat_node.setDriver('GV5', 0, uom=2)
                    existing_addrs.add(addr)

        nodes = get_nodes() if callable(get_nodes) else getattr(self, 'nodes', {})
        nodes_iterable = nodes.values() if isinstance(nodes, dict) else (nodes or [])
        for node in nodes_iterable:
            if getattr(node, 'address', None) != self.address:
                drivers = getattr(node, 'drivers', None)
                has_gv5 = isinstance(drivers, list) and any(
                    isinstance(d, dict) and d.get('driver') == 'GV5' for d in drivers
                )
                if has_gv5 or isinstance(node, ThermostatNode) or getattr(node, 'id', None) in ('thermostatf', 'thermostatc'):
                    if hasattr(node, 'setDriver'):
                        node.setDriver('GV5', 0, uom=2)

    def _handle_auth_expired(self, message: str = None) -> None:
        """Mark auth expired/unavailable, post PG3 Notice, and set Controller & thermostat nodes Offline."""
        if not message:
            if self._oauth_refresh_failed or self._is_oauth_token_expired() or self.disco == 1:
                message = "NuHeat authentication has expired. Please click 'Authenticate' in the PG3 dashboard to re-link your NuHeat account."
            else:
                message = "Please click 'Authenticate' in the PG3 dashboard to link your NuHeat account."

        if not self._auth_expired:
            LOGGER.error(f"NuHeat authentication unavailable or expired — setting nodes Offline: {message}")

        self._auth_expired = True
        if hasattr(self.Notices, '__setitem__'):
            self.Notices['auth'] = message
        self._set_all_nodes_offline()

    def _handle_auth_restored(self) -> None:
        """Clear expired auth Notice and restore Controller Online status after successful API call."""
        was_expired = self._auth_expired
        self._auth_expired = False
        self._oauth_refresh_failed = False
        self._delete_notice('auth')
        if was_expired:
            LOGGER.info("NuHeat authentication restored — setting Controller Online.")
            self.setDriver('ST', 1, uom=2)

    def get_access_token(self):
        try:
            token = self.oauth.getAccessToken()
        except (ValueError, KeyError, AttributeError) as e:
            LOGGER.debug(f"NuHeat getAccessToken: {e}")
            token = None

        if token and (self._oauth_refresh_failed or self._is_oauth_token_expired()):
            LOGGER.error("NuHeat OAuth token is expired and refresh failed.")
            self._handle_auth_expired(
                "NuHeat authentication has expired. Please click 'Authenticate' in the PG3 dashboard to re-link your NuHeat account."
            )
            return None

        return token

    def is_oauth_configured(self):
        oauth_cfg = getattr(self.oauth, '_oauthConfig', {})
        override = getattr(self.oauth, '_oauthConfigOverride', {})
        client_id = self.client_id or (oauth_cfg.get('client_id') if hasattr(oauth_cfg, 'get') else None) or (override.get('client_id') if hasattr(override, 'get') else None)
        client_secret = self.client_secret or (oauth_cfg.get('client_secret') if hasattr(oauth_cfg, 'get') else None) or (override.get('client_secret') if hasattr(override, 'get') else None)
        return bool(client_id and client_secret)

    def update_oauth_config(self):
        """Updates OAuth settings if credentials were provided in customParams, customNs, or controller attributes."""
        with self.oauth_lock:
            client_id = self.client_id or self.customParams.get('clientId') or self.customParams.get('client_id')
            client_secret = self.client_secret or self.customParams.get('clientSecret') or self.customParams.get('client_secret')
            if client_id and client_secret:
                self.client_id = client_id
                self.client_secret = client_secret
                self.oauthReady = True
                oauth_cfg = {
                    'name': 'Nuheat',
                    'client_id': client_id,
                    'client_secret': client_secret,
                    'auth_endpoint': 'https://identity.mynuheat.com/connect/authorize',
                    'token_endpoint': 'https://identity.mynuheat.com/connect/token',
                    'scope': 'openapi openid profile offline_access',
                    'addScope': True,
                    'addRedirect': True
                }
                if hasattr(self.oauth, 'updateOauthSettings'):
                    self.oauth.updateOauthSettings(oauth_cfg)
                # If customNsHandler('oauth') hasn't initialized _oauthConfig, initialize it now
                if hasattr(self.oauth, '_oauthConfigInitialized') and not self.oauth._oauthConfigInitialized:
                    if hasattr(self.oauth, 'customNsHandler'):
                        self.oauth.customNsHandler('oauth', {})
                self._delete_notice('oauth_creds')

    def customNsHandler(self, key, data):
        LOGGER.debug(f"customNsHandler called for {key}: {data}")
        try:
            # Polyglot sends empty customns values as empty strings ('') instead of dicts
            if isinstance(data, str) or not isinstance(data, dict):
                data = {}

            if key == 'oauth':
                # Check if credentials exist in customparams or controller attributes
                self.update_oauth_config()

                # Extract credentials if PG3 OAuth setup provided them in data
                client_id = data.get('client_id') or data.get('clientId') or self.client_id
                client_secret = data.get('client_secret') or data.get('clientSecret') or self.client_secret
                if client_id:
                    self.client_id = client_id
                if client_secret:
                    self.client_secret = client_secret

                override = getattr(self.oauth, '_oauthConfigOverride', {})
                has_client = bool(self.client_id or (isinstance(override, dict) and override.get('client_id')))
                has_secret = bool(self.client_secret or (isinstance(override, dict) and override.get('client_secret')))

                # If PG3 sends empty oauth data and no credentials have been configured yet,
                # do not pass empty data to self.oauth to avoid spurious error logs from udi_interface
                if not (has_client and has_secret):
                    LOGGER.info("OAuth configuration is pending credentials in PG3 configuration.")
                    self.customNsDone = True
                    self.customNsHandlerDone = True
                    return

                # If credentials are present, update oauth override and delegate to udi_interface.OAuth
                oauth_cfg = {
                    'name': 'Nuheat',
                    'client_id': self.client_id,
                    'client_secret': self.client_secret,
                    'auth_endpoint': 'https://identity.mynuheat.com/connect/authorize',
                    'token_endpoint': 'https://identity.mynuheat.com/connect/token',
                    'scope': 'openapi openid profile offline_access',
                    'addScope': True,
                    'addRedirect': True
                }
                if hasattr(self.oauth, 'updateOauthSettings'):
                    self.oauth.updateOauthSettings(oauth_cfg)

                if hasattr(self.oauth, 'customNsHandler'):
                    self.oauth.customNsHandler(key, data)

                self.oauthReady = True
                LOGGER.debug("OAuth configuration automatically populated from PG3 OAuth setup")

            elif key == 'oauthTokens':
                self._oauth_refresh_failed = False
                if hasattr(self.oauth, 'customNsHandler'):
                    self.oauth.customNsHandler(key, data)

            if key in ('oauth', 'oauthTokens'):
                self.customNsDone = True
                self.customNsHandlerDone = True
            LOGGER.debug(f"customNsHandler finished for {key}")
        except Exception as e:
            LOGGER.error(f"Error handling customNs {key}: {e}")

    def configDoneHandler(self):
        LOGGER.info("configDoneHandler: PG3 initial configuration messages complete.")
        self.configDone = True
        self.config_done = True

    def oauthHandler(self, token):
        try:
            wait_seconds = 0
            while not (self.customParam_done or self.handleCustomParamsDone) and wait_seconds < 5:
                time.sleep(0.5)
                wait_seconds += 0.5

            self._oauth_refresh_failed = False
            self._auth_expired = False
            if hasattr(self, 'NuHeat') and self.NuHeat is not None:
                self.NuHeat.auth_error = False

            self.oauth.oauthHandler(token)
            self._delete_notice('auth')
            self.setDriver('ST', 1, uom=2)
            LOGGER.info("NuHeat OAuth token received successfully!")
            self.discover()
        except Exception as e:
            LOGGER.error(f"Error in oauthHandler: {e}")

    def get_configured_temp_unit(self):
        """Returns 'C', 'F', or None if not configured in customParams."""
        for key in ('temp_unit', 'temp_unt', 'TEMP_UNIT', 'TEMP_UNT'):
            if key in self.customParams:
                val = self.customParams[key]
                if val:
                    raw = str(val).strip().upper()
                    if raw.startswith('C'):
                        return 'C'
                    elif raw.startswith('F'):
                        return 'F'

        rawdata = getattr(self.customParams, '_rawdata', None)
        if isinstance(rawdata, dict):
            for key, val in rawdata.items():
                if key.lower() in ('temp_unit', 'temp_unt'):
                    raw = str(val).strip().upper()
                    if raw.startswith('C'):
                        return 'C'
                    elif raw.startswith('F'):
                        return 'F'
        return None

    def customParamsHandler(self, data):
        LOGGER.debug(f"customParamsHandler called with {len(data) if hasattr(data, '__len__') else 'unknown'} params")
        self.customParams.load(data)
        if 'tz' in self.customParams and self.customParams['tz']:
            self.tz = self.customParams['tz']
        else:
            self.tz = "America/New_York"
            self.customParams['tz'] = self.tz

        prev_temp_unit = self.temp_unit
        configured_unit = self.get_configured_temp_unit()
        if configured_unit:
            self.temp_unit = configured_unit
            self.temp_uom = 4 if configured_unit == 'C' else 17
            self.temp_unit_ready = True
        else:
            # Pre-populate temp_unit so it displays in PG3 Custom Configuration Parameters
            self.customParams['temp_unit'] = 'F'
            self.temp_unit = 'F'
            self.temp_uom = 17
            self.temp_unit_ready = True

        if self.temp_unit != prev_temp_unit:
            self.update_profile()
            if self.disco == 1:
                LOGGER.info(f"Temperature unit changed from {prev_temp_unit} to {self.temp_unit}; re-discovering nodes...")
                self.discover()
            else:
                get_nodes = getattr(self.poly, 'getNodes', None)
                nodes = get_nodes() if callable(get_nodes) else getattr(self, 'nodes', {})
                nodes_iterable = nodes.values() if isinstance(nodes, dict) else nodes
                for node in nodes_iterable:
                    if hasattr(node, 'temp_uom'):
                        node.temp_uom = self.temp_uom
                        if hasattr(node, 'update_info'):
                            node.update_info()
                        if hasattr(node, 'update_energy'):
                            node.update_energy()

        prev_time_uom = self.time_uom
        self.time_uom = self._determine_time_uom()
        apply_driver_names(self, use_dynamic=self._is_dynamic_profile_supported(), time_uom=self.time_uom, temp_unit=self.temp_unit)
        if self.time_uom != prev_time_uom:
            LOGGER.info(f"Time UOM changed from {prev_time_uom} to {self.time_uom}")
            self.setDriver('TIME', self.get_current_time(), uom=self.time_uom)
            self.update_profile()
            get_nodes = getattr(self.poly, 'getNodes', None)
            nodes = get_nodes() if callable(get_nodes) else getattr(self, 'nodes', {})
            nodes_iterable = nodes.values() if isinstance(nodes, dict) else nodes
            for node in nodes_iterable:
                if hasattr(node, 'time_uom'):
                    node.time_uom = self.time_uom
                    apply_driver_names(node, use_dynamic=self._is_dynamic_profile_supported(), time_uom=self.time_uom, temp_unit=getattr(node, 'temp_unit', self.temp_unit))
                    if hasattr(node, 'setDriver'):
                        node_time = getattr(node, 'get_current_time', lambda: get_current_timestamp(self.time_uom, getattr(node, 'start_time', None)))()
                        node.setDriver('TIME', node_time, uom=self.time_uom)

        self.update_oauth_config()
        self.handleCustomParamsDone = True
        self.customParam_done = True
        LOGGER.debug(f"customParamsHandler finished: tz={self.tz}, temp_unit={self.temp_unit} (uom {self.temp_uom}), time_uom={self.time_uom}")

    def start(self):
        LOGGER.info('Starting NuHeat NodeServer...')
        if not hasattr(self, 'start_time') or not self.start_time:
            self.start_time = int(time.time())

        # In PG3 multi-threaded startup, ensure customParams, customNS, and config are handled before starting
        wait_seconds = 0
        max_wait = 15
        while not (self.customParam_done and self.customNsDone and self.config_done and self.oauthReady) and wait_seconds < max_wait:
            LOGGER.info(
                f"Waiting for node to initialize: customParams={self.customParam_done}, "
                f"customNS={self.customNsDone}, configDone={self.config_done}, oauthReady={self.oauthReady} ({wait_seconds}s)"
            )
            time.sleep(1)
            wait_seconds += 1

        self.time_uom = self._determine_time_uom()
        apply_driver_names(self, use_dynamic=self._is_dynamic_profile_supported(), time_uom=self.time_uom, temp_unit=self.temp_unit)
        self.update_profile()

        if not self.is_oauth_configured():
            LOGGER.warning("NuHeat OAuth credentials (clientId & clientSecret) are missing. Please configure them in PG3.")
            if hasattr(self.Notices, '__setitem__'):
                self.Notices['oauth_creds'] = "OAuth credentials required: Please configure 'clientId' and 'clientSecret' in Custom Configuration Parameters."
        else:
            self._delete_notice('oauth_creds')

        token = self.get_access_token()
        if token:
            self._auth_expired = False
            self._delete_notice('auth')
            self.setDriver('ST', 1, uom=2)
            # Wait to determine temperature unit before creating nodes
            self._determine_temp_unit()
            self.discover()
            if not self._auth_expired:
                self.longPoll()
        else:
            LOGGER.warning("NuHeat is not authenticated. Please click 'Authenticate' in the PG3 dashboard.")
            self._handle_auth_expired()

    def poll(self, polltype):
        if 'shortPoll' in polltype:
            self.shortPoll()
        elif 'longPoll' in polltype:
            self.longPoll()

    def heartbeat(self):
        """Toggle DON / DOF command to indicate node server heartbeat."""
        if self.hb_state == 0:
            self.hb_state = 1
            if hasattr(self, 'reportCmd'):
                self.reportCmd('DON')
        else:
            self.hb_state = 0
            if hasattr(self, 'reportCmd'):
                self.reportCmd('DOF')

    def _batch_get_thermostats(self, caller: str):
        """Fetch all thermostats in a single call. Returns (stats_by_serial, auth_failed)."""
        if not hasattr(self, 'NuHeat') or self.NuHeat is None:
            return None, False
        try:
            all_stats = self.NuHeat.get_thermostat()
            if getattr(self.NuHeat, 'auth_error', False) is True:
                self._handle_auth_expired(
                    "NuHeat authentication has expired. Please click 'Authenticate' in the PG3 dashboard to re-link your NuHeat account."
                )
                return None, True
            if isinstance(all_stats, list):
                return {str(s.get('serialNumber')): s for s in all_stats if isinstance(s, dict)}, False
            if isinstance(all_stats, dict) and 'serialNumber' in all_stats:
                return {str(all_stats.get('serialNumber')): all_stats}, False
        except Exception as e:
            LOGGER.warning(f"Batch get_thermostat failed in {caller}, falling back to per-node queries: {e}")
        return None, False

    def shortPoll(self):
        self.heartbeat()
        if self.disco == 1:
            get_nodes = getattr(self.poly, 'getNodes', None)
            nodes = get_nodes() if callable(get_nodes) else getattr(self, 'nodes', {})
            nodes_iterable = nodes.values() if isinstance(nodes, dict) else nodes

            # Batch retrieve all thermostat states in a single API call
            stats_by_serial, auth_failed = self._batch_get_thermostats('shortPoll')
            if auth_failed:
                return False

            any_success = False
            for node in nodes_iterable:
                if getattr(node, 'address', None) != self.address and hasattr(node, 'update_info'):
                    try:
                        stat_data = stats_by_serial.get(str(node.address)) if stats_by_serial is not None else None
                        if node.update_info(stat=stat_data):
                            any_success = True
                        elif getattr(self.NuHeat, 'auth_error', False) is True:
                            self._handle_auth_expired(
                                "NuHeat authentication has expired. Please click 'Authenticate' in the PG3 dashboard to re-link your NuHeat account."
                            )
                            return False
                    except Exception as e:
                        LOGGER.error(f"Error in shortPoll updating node {getattr(node, 'address', '')}: {e}")
            if any_success:
                if self._auth_expired:
                    self._handle_auth_restored()
                self.setDriver('TIME', self.get_current_time(), uom=self.time_uom)
            return any_success
        if self._oauth_refresh_failed or self._is_oauth_token_expired():
            self._handle_auth_expired(
                "NuHeat authentication has expired. Please click 'Authenticate' in the PG3 dashboard to re-link your NuHeat account."
            )
        return False

    def longPoll(self):
        if self.disco == 1:
            get_nodes = getattr(self.poly, 'getNodes', None)
            nodes = get_nodes() if callable(get_nodes) else getattr(self, 'nodes', {})
            nodes_iterable = nodes.values() if isinstance(nodes, dict) else nodes

            # Batch retrieve all thermostat states in a single API call for info update
            stats_by_serial, auth_failed = self._batch_get_thermostats('longPoll')
            if auth_failed:
                return False

            any_success = False
            for node in nodes_iterable:
                if getattr(node, 'address', None) != self.address:
                    if hasattr(node, 'update_info'):
                        try:
                            stat_data = stats_by_serial.get(str(node.address)) if stats_by_serial is not None else None
                            if node.update_info(stat=stat_data):
                                any_success = True
                        except Exception as e:
                            LOGGER.error(f"Error in longPoll updating node info {getattr(node, 'address', '')}: {e}")
                    if getattr(self.NuHeat, 'auth_error', False) is True:
                        self._handle_auth_expired(
                            "NuHeat authentication has expired. Please click 'Authenticate' in the PG3 dashboard to re-link your NuHeat account."
                        )
                        return False
                    if hasattr(node, 'update_energy'):
                        try:
                            if node.update_energy():
                                any_success = True
                        except Exception as e:
                            LOGGER.error(f"Error in longPoll updating node energy {getattr(node, 'address', '')}: {e}")
                    if getattr(self.NuHeat, 'auth_error', False) is True:
                        self._handle_auth_expired(
                            "NuHeat authentication has expired. Please click 'Authenticate' in the PG3 dashboard to re-link your NuHeat account."
                        )
                        return False
            if any_success:
                if self._auth_expired:
                    self._handle_auth_restored()
                self.setDriver('TIME', self.get_current_time(), uom=self.time_uom)
            return any_success
        if self._oauth_refresh_failed or self._is_oauth_token_expired():
            self._handle_auth_expired(
                "NuHeat authentication has expired. Please click 'Authenticate' in the PG3 dashboard to re-link your NuHeat account."
            )
        return False

    def discover(self, *args, **kwargs):
        token = self.get_access_token()
        if not token:
            LOGGER.warning("Discover aborted: NuHeat is not authenticated.")
            self._handle_auth_expired()
            return

        # Wait and ensure temperature unit is resolved before creating nodes
        self._determine_temp_unit()
        if getattr(self.NuHeat, 'auth_error', False) is True:
            LOGGER.warning("Discover aborted: NuHeat authentication failed or expired.")
            if not self._auth_expired:
                self._handle_auth_expired()
            return

        thermostats = self.NuHeat.get_thermostat()
        if not thermostats:
            LOGGER.warning("No thermostats found or error retrieving thermostats.")
            if getattr(self.NuHeat, 'auth_error', False) is True and not self._auth_expired:
                self._handle_auth_expired()
            return

        self._auth_expired = False
        self._delete_notice('auth')
        self.setDriver('ST', 1, uom=2)

        if isinstance(thermostats, dict):
            thermostats = [thermostats]

        self.setDriver('TIME', self.get_current_time(), uom=self.time_uom)

        target_node_cls = ThermostatNode_C if self.temp_unit == 'C' else ThermostatNode_F
        target_node_id = target_node_cls.id

        add_node = getattr(self.poly, 'addNode', getattr(self, 'addNode', None))
        if not callable(add_node):
            return

        for stat in thermostats:
            raw_address = str(stat['serialNumber'])
            if hasattr(self.poly, 'getValidAddress') and callable(self.poly.getValidAddress):
                val_address = self.poly.getValidAddress(raw_address)
                stat_address = str(val_address) if val_address is not None else raw_address
            else:
                stat_address = raw_address

            raw_name = stat.get('name') or f"NuHeat {stat_address}"
            if hasattr(self.poly, 'getValidName') and callable(self.poly.getValidName):
                val_name = self.poly.getValidName(raw_name)
                name = str(val_name) if val_name is not None else raw_name
            else:
                name = raw_name
            energy_log_day_address = "eld" + stat_address
            energy_log_week_address = "elw" + stat_address
            energy_log_year_address = "ely" + stat_address

            # Check existing node
            existing_node = None
            if hasattr(self.poly, '_nodes') and isinstance(self.poly._nodes, dict):
                existing_node = self.poly._nodes.get(stat_address)
            if existing_node is None and hasattr(self.poly, 'getNode'):
                existing_node = self.poly.getNode(stat_address)
            elif existing_node is None and hasattr(self, 'nodes') and isinstance(self.nodes, dict):
                existing_node = self.nodes.get(stat_address)

            needs_deletion = False
            if existing_node is not None:
                current_primary = None
                if isinstance(existing_node, dict):
                    current_primary = existing_node.get('primaryNode') or existing_node.get('primary')
                    existing_id = existing_node.get('nodeDefId') or existing_node.get('id')
                else:
                    current_primary = getattr(existing_node, 'primary', None) or getattr(existing_node, 'primaryNode', None)
                    existing_id = getattr(existing_node, 'id', None)

                if (current_primary and current_primary != stat_address) or (existing_id and existing_id != target_node_id):
                    LOGGER.info(
                        f"Node {stat_address} requires recreation (existing id={existing_id}, target={target_node_id}, "
                        f"primary={current_primary}). Deleting before recreation..."
                    )
                    needs_deletion = True

            if needs_deletion and hasattr(self.poly, 'delNode'):
                self._confirmed_node_addresses.discard(stat_address)
                self.poly.delNode(stat_address)
                self._wait_for_node_deleted(stat_address, timeout=5.0)

            stat_node = target_node_cls(self.poly, stat_address, stat_address, name, self, temp_uom=self.temp_uom, time_uom=self.time_uom)
            LOGGER.info(f"Adding thermostat node {stat_address} ({name}) as {stat_node.id}...")
            add_node(stat_node)

            # Wait for PG3 confirmation of this node serially (1 by 1)
            confirmed = self._wait_for_node_confirmed(stat_address, timeout=10.0)
            if not confirmed:
                LOGGER.warning(f"Timeout waiting for PG3 confirmation of node {stat_address}; proceeding.")

            try:
                stat_node.update_info()
                stat_node.update_energy()
            except Exception as e:
                LOGGER.error(f"Error updating thermostat {stat_address} on discovery: {e}")

            # Clean up any legacy energy child nodes from previous versions
            for child_addr in (energy_log_day_address, energy_log_week_address, energy_log_year_address):
                legacy_child = None
                if hasattr(self.poly, '_nodes') and isinstance(self.poly._nodes, dict):
                    legacy_child = self.poly._nodes.get(child_addr)
                if legacy_child is None and hasattr(self.poly, 'getNode'):
                    legacy_child = self.poly.getNode(child_addr)
                elif legacy_child is None and hasattr(self, 'nodes') and isinstance(self.nodes, dict):
                    legacy_child = self.nodes.get(child_addr)

                if legacy_child is not None:
                    LOGGER.info(f"Removing legacy child node {child_addr} from PG3...")
                    if hasattr(self.poly, 'delNode'):
                        self.poly.delNode(child_addr)
                        self._wait_for_node_deleted(child_addr, timeout=3.0)

        self.disco = 1

    def update_nodes(self, command=None):
        """Forces an immediate update across all nodes (executes longPoll)."""
        LOGGER.info('Forcing update across all nodes...')
        self.longPoll()
        return True

    def stop(self):
        """Clean up resources on node server stop."""
        LOGGER.info('NuHeat plugin stopping...')
        self.setDriver('ST', 0, uom=2)
        if hasattr(self, 'NuHeat') and hasattr(self.NuHeat, 'close'):
            self.NuHeat.close()

    commands = {
        'UPDATE': update_nodes,
    }


if __name__ == "__main__":
    try:
        LOGGER.info(f'Starting NuHeat Polyglot interface v{VERSION}...')

        polyglot = udi_interface.Interface([])
        polyglot.start(VERSION)
        if hasattr(polyglot, 'setCustomParamsDoc'):
            polyglot.setCustomParamsDoc()
        control = Controller(polyglot, 'controller', 'controller', 'NuHeat')
        polyglot.ready()
        polyglot.runForever()
    except (KeyboardInterrupt, SystemExit):
        sys.exit(0)
