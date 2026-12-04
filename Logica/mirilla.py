import re

try:
    from Logica.analizador import func_header, expresion_regular
except ImportError:
    from analizador import func_header, expresion_regular

ELIMINAR_FUNCIONES_SIN_USO = True

_ID = expresion_regular
_DECL_LLAMADA = re.compile(rf"^(ETR|RN|CDNC)\s+({_ID})\s*=\s*({_ID})\s*\((.*?)\)\s*;$")
_RETURN_VAR = re.compile(rf"^return\s+({_ID})\s*;$")
_RETURN_LLAMADA = re.compile(rf"^return\s+({_ID})\s*\((.*?)\)\s*;$")


def _funciones(lineas):
    res, i = [], 0
    while i < len(lineas):
        m = re.match(func_header, lineas[i].strip())
        if not m:
            i += 1
            continue
        prof, j = 1, i + 1
        while j < len(lineas) and prof > 0:
            s = lineas[j].strip()
            if s.endswith("{"):
                prof += 1
            elif s == "}":
                prof -= 1
            j += 1
        partes = [
            p.strip().split()
            for p in m.group(3).split(",")
            if p.strip()
        ]

        params = [p[-1] for p in partes]

        tipos_params = [p[0] for p in partes]

        res.append({
            "tipo": m.group(1),
            "nombre": m.group(2),
            "params": params,
            "tipos_params": tipos_params,
            "ini": i,
            "fin": j - 1
        })
        i = j
    return res


def _args(texto):
    return [a.strip() for a in texto.split(",")] if texto.strip() else []


def _destino_si_intermedia(f, lineas, por_nombre):
    """Devuelve el nombre de la función a la que f solo delega, o None."""
    cuerpo = [l.strip() for l in lineas[f["ini"] + 1:f["fin"]] if l.strip()]
    objetivo = args = None
    if len(cuerpo) == 1:
        m = _RETURN_LLAMADA.match(cuerpo[0])
        if m:
            objetivo, args = m.group(1), _args(m.group(2))
    elif len(cuerpo) == 2:
        m1, m2 = _DECL_LLAMADA.match(cuerpo[0]), _RETURN_VAR.match(cuerpo[1])
        if m1 and m2 and m1.group(2) == m2.group(1) and m1.group(1) == f["tipo"]:
            objetivo, args = m1.group(3), _args(m1.group(4))
    if objetivo is None or objetivo == f["nombre"] or objetivo not in por_nombre:
        return None
    t = por_nombre[objetivo]

    if args != f["params"] or len(t["params"]) != len(args) or t["tipo"] != f["tipo"]:
        return None

    if f["tipos_params"] != t["tipos_params"]:
        return None

    return objetivo


def _llamadas(nombre, lineas, excluir=range(0)):
    patron = re.compile(
        rf"{re.escape(nombre)}(?![0-9])\s*\("
    )

    return sum(
        len(patron.findall(re.sub(r'"[^"]*"', ' ', l)))
        for i, l in enumerate(lineas)
        if i not in excluir
        and not re.match(func_header, l.strip())
    )


def aplicar_mirilla(codigo):
    """Devuelve (codigo_nuevo, cambios). 'cambios' describe lo que se eliminó o sustituyó."""
    lineas = codigo.splitlines()
    cambios = []

    while True:
        funcs = _funciones(lineas)
        por_nombre = {f["nombre"]: f for f in funcs}
        hallada = None
        for f in funcs:
            destino = _destino_si_intermedia(f, lineas, por_nombre)
            if destino:
                hallada = (f, destino)
                break
        if not hallada:
            break
        f, destino = hallada
        patron = re.compile(rf"{re.escape(f['nombre'])}(?![0-9])(?=\s*\()")
        rango = set(range(f["ini"], f["fin"] + 1))
        nuevas = []
        for i, l in enumerate(lineas):
            if i in rango:
                continue

            partes = re.split(r'("[^"]*")', l)

            for j in range(0, len(partes), 2):
                partes[j] = patron.sub(destino, partes[j])

            nuevas.append("".join(partes))
        lineas = nuevas
        cambios.append(f"{f['nombre']} solo llamaba a {destino}: se eliminó y sus llamadas ahora llaman a {destino}")

    if ELIMINAR_FUNCIONES_SIN_USO:
        while True:
            quitada = False
            for f in _funciones(lineas):
                rango = range(f["ini"], f["fin"] + 1)
                if _llamadas(f["nombre"], lineas, excluir=set(rango)) == 0:
                    lineas = [l for i, l in enumerate(lineas) if i not in rango]
                    cambios.append(f"{f['nombre']} nunca se llama: se eliminó")
                    quitada = True
                    break
            if not quitada:
                break

    return "\n".join(lineas) + ("\n" if codigo.endswith("\n") else ""), cambios