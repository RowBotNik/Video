"""Windows-only recycling. No permanent-delete fallback."""
import ctypes as c
from ctypes import wintypes as w
from uuid import UUID

from studio_media import signature


def recycle(path, result, source_id, result_id):
    """Use the Windows shell only on local fixed disks, after checking file identity."""
    if (not path.is_absolute() or path.drive.startswith("\\") or path.is_symlink()
            or not path.is_file() or path.resolve() != path or result.samefile(path)
            or c.windll.kernel32.GetDriveTypeW(str(path.anchor)) != 3):
        raise OSError("La source doit être un fichier local sur un disque fixe.")
    if signature(path) != source_id or signature(result) != result_id:
        raise OSError("Un des fichiers a changé pendant le traitement.")
    _shell_recycle(path)
    if path.exists():
        raise OSError("Windows a refusé la mise à la Corbeille.")


def _shell_recycle(path):
    # IFileOperation with RECYCLEONDELETE (Windows 8+). Request a warning if
    # the shell would destroy the file, and veto non-recycling operations.
    ptr = c.c_void_p
    hr = c.c_long
    def guid(value):
        return c.create_string_buffer(UUID(value).bytes_le, 16)

    def invoke(obj, slot, *args):
        table = c.cast(obj, c.POINTER(c.POINTER(ptr))).contents
        method = c.WINFUNCTYPE(hr, ptr, *(type(arg) for arg in args))(table[slot])
        code = method(obj, *args)
        if code < 0:
            raise OSError(f"Corbeille inaccessible (0x{code & 0xffffffff:08X}).")

    # IFileOperationProgressSink, kept alive until PerformOperations returns.
    unknown = guid("00000000-0000-0000-c000-000000000046")
    sink_iid = guid("04b0f1a7-9490-44bc-96e1-4296a31252e2")
    def query(this, iid, out):
        if c.string_at(iid, 16) in (unknown.raw, sink_iid.raw):
            out[0] = this
            return 0
        out[0] = None
        return -2147467262  # E_NOINTERFACE

    def before_delete(this, flags, item):
        return 0 if flags & 0x80 else -2147467260  # TSF_DELETE_RECYCLE_IF_POSSIBLE or E_ABORT

    callbacks = [c.WINFUNCTYPE(hr, ptr, ptr, c.POINTER(ptr))(query)]
    # AddRef, Release, Start/FinishOperations, Pre/Post Rename, Move, Copy,
    # Delete, New, UpdateProgress, ResetTimer, PauseTimer and ResumeTimer.
    for slot, argc in enumerate((0,0,0,1,3,5,4,6,4,6,2,4,3,7,2,0,0,0), 1):
        if slot == 11:
            callback = c.WINFUNCTYPE(hr, ptr, w.DWORD, ptr)(before_delete)
        else:
            callback = c.WINFUNCTYPE(hr, ptr, *([ptr]*argc))(lambda *_: 0)
        callbacks.append(callback)
    vtable = (ptr*len(callbacks))(*(c.cast(fn, ptr) for fn in callbacks))
    sink = c.pointer(c.cast(vtable, ptr))

    cls = guid("3ad05575-8857-4850-9277-11b85bdb8e09")
    iid = guid("947aab5f-0a5c-4c13-b4d6-4bf7836fc9f8")
    shell_item = guid("43826d1e-e718-42ee-bc55-a1e261c37bfe")
    op, item, aborted = ptr(), ptr(), w.BOOL()
    ole = c.oledll.ole32
    ole.CoInitializeEx(None, 2)
    try:
        ole.CoCreateInstance(cls, None, 1, iid, c.byref(op))
        c.oledll.shell32.SHCreateItemFromParsingName(str(path), None, shell_item, c.byref(item))
        # FOFX_RECYCLEONDELETE | FOFX_EARLYFAILURE | FOF_NOERRORUI |
        # FOF_NO_CONNECTED_ELEMENTS | FOF_WANTNUKEWARNING | FOF_NOCONFIRMATION | FOF_SILENT
        # FOF_ALLOWUNDO also asks the shell to set the recycle flag on PreDeleteItem.
        invoke(op, 5, w.DWORD(0x80000 | 0x100000 | 0x400 | 0x2000 | 0x4000 | 0x40 | 0x10 | 4))
        invoke(op, 18, item, c.cast(sink, ptr))  # DeleteItem
        invoke(op, 21)  # PerformOperations
        invoke(op, 22, c.pointer(aborted))
        if aborted.value:
            raise OSError("Mise à la Corbeille annulée.")
    finally:
        for obj in (item, op):
            if obj:
                invoke(obj, 2)  # Release
        c.windll.ole32.CoUninitialize()
