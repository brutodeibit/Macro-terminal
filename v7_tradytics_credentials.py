"""User-bound Windows DPAPI credential storage, outside the repository."""
import ctypes
from ctypes import wintypes
import getpass
import os
from pathlib import Path

class Blob(ctypes.Structure):
    _fields_=[('size',wintypes.DWORD),('data',ctypes.POINTER(ctypes.c_ubyte))]

def location():
    return Path(os.environ['LOCALAPPDATA'])/'MacroMonitor'/'tradytics-key.dpapi'

def protect(value, decrypt=False):
    buffer=ctypes.create_string_buffer(value)
    source=Blob(len(value),ctypes.cast(buffer,ctypes.POINTER(ctypes.c_ubyte)))
    output=Blob()
    crypt=ctypes.WinDLL('crypt32',use_last_error=True)
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.LocalFree.argtypes=[ctypes.c_void_p]
    kernel.LocalFree.restype=ctypes.c_void_p
    if decrypt:
        ok=crypt.CryptUnprotectData(ctypes.byref(source),None,None,None,None,1,ctypes.byref(output))
    else:
        ok=crypt.CryptProtectData(ctypes.byref(source),None,None,None,None,1,ctypes.byref(output))
    if not ok:
        raise OSError('Windows no pudo acceder a la credencial cifrada')
    try:
        return ctypes.string_at(output.data,output.size)
    finally:
        kernel.LocalFree(ctypes.cast(output.data,ctypes.c_void_p))

def get_key():
    key=os.environ.get('TRADYTICS_API_KEY')
    if key:return key
    if os.name!='nt':return None
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,'Environment') as settings:
            key=winreg.QueryValueEx(settings,'TRADYTICS_API_KEY')[0]
        if key:return key
    except OSError:pass
    try:
        return protect(location().read_bytes(),decrypt=True).decode('utf-8')
    except (OSError,ValueError,UnicodeError):
        return None

if __name__=='__main__':
    print('Macro Monitor · conexión con Tradytics')
    print('Copia tu clave API desde https://tradytics.com/developer/keys')
    key=getpass.getpass('Clave API (oculta): ').strip()
    if not key or any(c.isspace() for c in key):
        raise SystemExit('Clave vacía o con espacios. No se guardó.')
    target=location();target.parent.mkdir(parents=True,exist_ok=True)
    temporary=target.with_suffix('.tmp')
    temporary.write_bytes(protect(key.encode('utf-8')))
    temporary.replace(target)
    print('Credencial guardada con cifrado de tu usuario de Windows.')
    print('Selecciona Opciones en la actualización manual del Macro Monitor.')
