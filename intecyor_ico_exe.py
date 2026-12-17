import os
import struct
import subprocess
import traceback


def limpiar_ruta(ruta):
    return ruta.strip().strip('"').strip("'")


def actualizar_icono_exe(ruta_exe, ruta_ico):
    import win32api
    import win32con

    # Leer archivo .ico y parsear cabecera ICONDIR
    with open(ruta_ico, "rb") as f:
        ico_data = f.read()

    if len(ico_data) < 6:
        raise ValueError("El archivo .ico está corrupto o vacío.")

    reserved, ico_type, count = struct.unpack("<HHH", ico_data[:6])
    if ico_type != 1 or count < 1:
        raise ValueError("El archivo seleccionado no es un ícono válido de Windows (tipo 1).")

    # Cada entrada ICONDIRENTRY ocupa 16 bytes a partir del byte 6
    entries = []
    offset = 6
    for _ in range(count):
        if offset + 16 > len(ico_data):
            raise ValueError("Cabecera de ícono incompleta.")
        entry_bytes = ico_data[offset : offset + 16]
        (
            width,
            height,
            color_count,
            _reserved,
            planes,
            bit_count,
            bytes_in_res,
            image_offset,
        ) = struct.unpack("<BBBBHHII", entry_bytes)

        img_bytes = ico_data[image_offset : image_offset + bytes_in_res]
        if len(img_bytes) != bytes_in_res:
            raise ValueError("Los datos de imagen del .ico no coinciden con el tamaño declarado.")

        entries.append(
            {
                "width": width,
                "height": height,
                "color_count": color_count,
                "planes": planes,
                "bit_count": bit_count,
                "bytes_in_res": bytes_in_res,
                "image_bytes": img_bytes,
            }
        )
        offset += 16

    # Abrir el ejecutable para actualizar recursos (bPreserveRes = False limpia íconos previos)
    h_update = win32api.BeginUpdateResource(ruta_exe, False)
    try:
        # Eliminar íconos existentes del grupo 1 si existieran
        try:
            win32api.UpdateResource(h_update, win32con.RT_GROUP_ICON, 1, None)
        except Exception:
            pass

        # Insertar cada imagen individual (RT_ICON) con IDs 1..N
        # Construir estructura GRPICONDIR (6 bytes) + N * GRPICONDIRENTRY (14 bytes)
        grp_header = struct.pack("<HHH", 0, 1, count)
        grp_entries = bytearray()

        for idx, item in enumerate(entries, start=1):
            win32api.UpdateResource(
                h_update,
                win32con.RT_ICON,
                idx,
                item["image_bytes"],
                0,  # LANG_NEUTRAL
            )
            grp_entry = struct.pack(
                "<BBBBHHI",
                item["width"],
                item["height"],
                item["color_count"],
                0,
                item["planes"],
                item["bit_count"],
                item["bytes_in_res"],
            ) + struct.pack("<H", idx)  # nID (2 bytes)
            grp_entries.extend(grp_entry)

        grp_icon_data = grp_header + bytes(grp_entries)
        win32api.UpdateResource(
            h_update,
            win32con.RT_GROUP_ICON,
            1,
            grp_icon_data,
            0,  # LANG_NEUTRAL
        )

        win32api.EndUpdateResource(h_update, False)
    except Exception:
        try:
            win32api.EndUpdateResource(h_update, True)
        except Exception:
            pass
        raise


def main():
    try:
        import win32api  # noqa: F401
    except ImportError:
        print("[Error] Falta la librería 'pywin32'.")
        print("Instálala ejecutando en la terminal: pip install pywin32")
        return

    print("=== Inyector de Ícono (.ICO) a Ejecutable (.EXE) ===\n")

    ruta_exe = limpiar_ruta(input("Arrastra el archivo .EXE aquí o escribe su ruta: "))
    if not os.path.isfile(ruta_exe) or not ruta_exe.lower().endswith(".exe"):
        print(f"\n[Error] Ruta de .exe no válida o inexistente: {ruta_exe}")
        return

    ruta_ico = limpiar_ruta(input("Arrastra el archivo .ICO aquí o escribe su ruta: "))
    if not os.path.isfile(ruta_ico) or not ruta_ico.lower().endswith(".ico"):
        print(f"\n[Error] Ruta de .ico no válida o inexistente: {ruta_ico}")
        return

    actualizar_icono_exe(os.path.abspath(ruta_exe), os.path.abspath(ruta_ico))

    # Refrescar caché de íconos en Windows
    try:
        subprocess.run(["ie4uinit.exe", "-show"], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:
        pass

    print("\n[Éxito] Ícono aplicado directamente al ejecutable.")
    print("Si el Explorador de Windows sigue mostrando el ícono anterior, mueve el .exe a otra carpeta o reinicia el Explorador de Windows.")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        print("\n[Error al actualizar el ícono]:")
        traceback.print_exc()
    finally:
        input("\nPresiona ENTER para salir...")