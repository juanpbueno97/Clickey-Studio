import os
from PIL import Image

RESOLUCIONES_DISPONIBLES = [16, 24, 32, 48, 64, 128, 256]

def convertir_png_a_ico():
    print("=== Conversor de PNG a ICO ===\n")
    
    # 1. Pedir ruta del archivo
    ruta_png = input("Arrastra el archivo PNG aquí o escribe su ruta: ").strip().strip('"').strip("'")
    
    if not os.path.isfile(ruta_png):
        print(f"\n[Error] No se encontró el archivo en: {ruta_png}")
        return

    # 2. Mostrar menú de resoluciones
    print("\nResoluciones estándar disponibles:")
    for i, res in enumerate(RESOLUCIONES_DISPONIBLES, 1):
        print(f"  {i}. {res}x{res}")
    print("  0. Todas las resoluciones (Recomendado para Windows)")

    seleccion = input("\nElige los números separados por coma (ej: 1,3,5,7) o escribe 0: ").strip()

    # 3. Procesar selección
    tamanos_elegidos = []
    if seleccion == "0" or seleccion == "":
        tamanos_elegidos = [(res, res) for res in RESOLUCIONES_DISPONIBLES]
    else:
        try:
            indices = [int(x.strip()) for x in seleccion.split(",")]
            for idx in indices:
                if 1 <= idx <= len(RESOLUCIONES_DISPONIBLES):
                    res = RESOLUCIONES_DISPONIBLES[idx - 1]
                    tamanos_elegidos.append((res, res))
                else:
                    print(f"[Aviso] Opción {idx} ignorada (fuera de rango).")
        except ValueError:
            print("\n[Error] Entrada no válida. Debes ingresar números separados por comas.")
            return

    if not tamanos_elegidos:
        print("\n[Error] No se seleccionó ninguna resolución válida.")
        return

    # Eliminar duplicados y ordenar de menor a mayor
    tamanos_elegidos = sorted(list(set(tamanos_elegidos)))

    # 4. Convertir y guardar
    try:
        img = Image.open(ruta_png)
        
        # Convertir a RGBA para asegurar soporte de transparencia
        if img.mode != "RGBA":
            img = img.convert("RGBA")

        # Generar ruta de salida en la misma carpeta con el mismo nombre
        carpeta = os.path.dirname(ruta_png)
        nombre_base = os.path.splitext(os.path.basename(ruta_png))[0]
        ruta_ico = os.path.join(carpeta, f"{nombre_base}.ico")

        # Guardar con todas las capas de resolución elegidas
        img.save(ruta_ico, format="ICO", sizes=tamanos_elegidos)

        print(f"\n[Éxito] Ícono guardado en:\n{ruta_ico}")
        print(f"Resoluciones incluidas: {[f'{w}x{h}' for w, h in tamanos_elegidos]}")

    except Exception as e:
        print(f"\n[Error] Ocurrió un problema al convertir la imagen: {e}")

if __name__ == "__main__":
    convertir_png_a_ico()