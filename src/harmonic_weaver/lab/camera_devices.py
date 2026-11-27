"""Named Linux camera inventory. Query capabilities; never start streaming/model work."""
from pathlib import Path
import hashlib
import os
import struct
import sys
from threading import Lock
from time import monotonic


def query_capabilities(path):
    import fcntl
    buffer=bytearray(104)  # struct v4l2_capability; VIDIOC_QUERYCAP
    descriptor=os.open(path,os.O_RDONLY|os.O_NONBLOCK)
    try:fcntl.ioctl(descriptor,0x80685600,buffer,True)
    finally:os.close(descriptor)
    driver,card,bus,version,capabilities,device_caps,*_=struct.unpack('=16s32s32s6I',buffer)
    flags=device_caps if capabilities&0x80000000 else capabilities
    return {'name':card.split(b'\0')[0].decode('utf8',errors='replace'),'capture':bool(flags&(0x1|0x1000))}


class CameraDevices:
    def __init__(self,*,sys_root='/sys/class/video4linux',dev_root='/dev',platform=None,probe=query_capabilities):
        self.sys_root=Path(sys_root);self.dev_root=Path(dev_root);self.platform=platform or sys.platform;self.probe=probe

    def _entries(self):
        if not self.platform.startswith('linux'):return []
        aliases={}
        # A by-id alias is preferred; by-path identifies the physical port when no serial exists.
        for group in ('by-id','by-path'):
            for alias in sorted((self.dev_root/'v4l'/group).glob('*')):
                if alias.is_symlink():aliases.setdefault(str(alias.resolve()),str(alias))
        rows=[]
        for entry in sorted(self.sys_root.glob('video*'),key=lambda p:int(p.name[5:]) if p.name[5:].isdigit() else 100000):
            if not entry.name[5:].isdigit():continue
            index=int(entry.name[5:]);device=self.dev_root/entry.name
            try:name=(entry/'name').read_text().strip()
            except OSError:continue  # Hot-unplug during enumeration.
            reason=None
            try:
                capabilities=self.probe(device)
                if not capabilities['capture']:continue  # Metadata/output nodes are not cameras.
                name=capabilities['name'] or name
            except FileNotFoundError:continue
            except PermissionError:
                # Without capabilities, do not advertise secondary metadata nodes as usable.
                try:
                    if (entry/'index').read_text().strip()!='0':continue
                except OSError:continue
                reason='Sin permiso para consultar esta cámara.'
            except OSError:continue
            path=aliases.get(str(device.resolve()),str(device))
            stable=path if path!=str(device) else str(entry.resolve())
            identifier='cam-'+hashlib.sha256(stable.encode()).hexdigest()[:32]
            if index>32:reason='Índice fuera del rango admitido por este laboratorio.'
            rows.append({'id':identifier,'label':name,'index':index,'available':reason is None,'reason':reason,'_path':path})
        return rows

    def snapshot(self):
        return {'supported':self.platform.startswith('linux'),'cameras':[{k:v for k,v in row.items() if not k.startswith('_')} for row in self._entries()],
                'scope':'laboratory_host','streaming_started':False}

    def resolve(self,identifier):
        row=next((row for row in self._entries() if row['id']==identifier),None)
        if row is None:raise ValueError('La cámara elegida ya no está conectada. Actualizá cámaras y elegila de nuevo.')
        if not row['available']:raise ValueError(row['reason'])
        return row


class HostCameraControls:
    """Share the host inventory and the native source writer with projections."""

    def __init__(self, devices, runtime, capture, perception):
        self.devices = devices
        self.runtime = runtime
        self.capture = capture
        self.perception = perception
        self._inventory_lock = Lock()
        self._inventory = {}
        self._refresh_at = 0.

    def recording(self):
        return self.capture.recording_active()

    def inventory(self):
        # A shared two-second read window prevents each projection from
        # opening and querying all V4L2 descriptors on every state tick.
        with self._inventory_lock:
            if monotonic() >= self._refresh_at:
                self._inventory = self.devices().snapshot()
                self._refresh_at = monotonic() + 2
            return self._inventory

    def projection(self, source):
        inventory = self.inventory()
        active = source.get("camera") or {}
        status = active.get("status") or "idle"
        if status == "ready" and (active.get("sample_age_ms") or 0) > 2000:
            status = "stalled"
        return {"supported": inventory["supported"], "configured": self.perception is not None,
                "recording": self.recording(), "status": status, "active_device": active.get("device_id"),
                "rotation": active.get("rotation_degrees", 0), "active_index": active.get("index"),
                "cameras": [{"id": camera["id"], "label": camera["label"], "index": camera["index"]}
                            for camera in inventory["cameras"][:32] if camera["available"]]}

    def start(self, device_id, index, settings, *, expected_revision=None):
        with self.capture.lock:
            if self.recording():
                raise ValueError("Detené la grabación antes de cambiar la cámara.")
            guard = {} if expected_revision is None else {"expected_revision": expected_revision}
            if device_id is not None:
                device = self.devices().resolve(device_id)
                return self.runtime.open_camera(device["index"], settings, device_path=device["_path"],
                                                device_id=device["id"], **guard)
            return self.runtime.open_camera(index, settings, **guard)

    def start_named(self, device_id, rotation, source_revision):
        return self.start(device_id, None, self.with_rotation(rotation), expected_revision=source_revision)

    def start_indexed(self, index, rotation, source_revision):
        return self.start(None, index, self.with_rotation(rotation), expected_revision=source_revision)

    def with_rotation(self, rotation):
        if self.perception is None:
            raise ValueError("Configurá el seguimiento en el equipo del laboratorio.")
        return self.perception.model_copy(update={"camera_rotation_degrees": rotation})

    def stop(self, *, expected_revision=None, camera_only=False):
        with self.capture.lock:
            if self.recording():
                raise ValueError("Detené la grabación antes de apagar la cámara.")
            self.runtime.close_source(expected_revision=expected_revision, camera_only=camera_only)

    def stop_camera(self, source_revision):
        self.stop(expected_revision=source_revision, camera_only=True)
