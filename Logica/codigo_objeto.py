import re

PREFIJO_ETIQUETA = "ET"
LIMPIAR_NOMBRES = False

MNEMONICO = {"+": "ADD", "-": "SUB"}
SALTO_COND = {"<": "LT", ">": "GT", "<=": "LE", ">=": "GE", "==": "EQ", "!=": "NE"}
SALTO_INVERSO = {"LT": "GE", "GT": "LE", "LE": "GT", "GE": "LT", "EQ": "NE", "NE": "EQ"}
FUSIONAR_SALTOS = False
POOL = ["AX", "BX", "CX", "DX"]


def _es_temp(x):
    return isinstance(x, str) and re.fullmatch(r"T\d+", x) is not None

def _fam(r):
    return r[0]

def _es8(r):
    return r[1] in "LH"

def _low(r):
    return r if _es8(r) else r[0] + "L"

def _como(r, modelo):
    if _es8(modelo):
        return _low(r)
    return r if not _es8(r) else r[0] + "X"

def _otra_fam(r):
    cambio = {"A": "B", "B": "A"}
    return cambio.get(r[0], r[0]) + r[1]


class GeneradorObjeto:
    def __init__(self, triplos):
        self.t = triplos
        self.n = len(triplos)
        self.filas = []
        self.loc = {}
        self.pend = {}
        self.ultimo_cmp = None
        self.i = 0
        self.etq_pend = []
        self.usadas = set()
        self.destinos = self._destinos()

    def _destinos(self):
        d = set()
        for i, (obj, fuente, op, _) in enumerate(self.t):
            if op == "JMP" and isinstance(fuente, int):
                d.add(fuente)
            elif fuente in ("TRUE", "FALSE") and isinstance(op, int):
                d.add(op)
            elif self._es_dir_retorno(i):
                d.add(int(fuente))
        return d

    def _es_dir_retorno(self, i):
        obj, fuente, op, _ = self.t[i]
        return (op == "=" and _es_temp(obj) and isinstance(fuente, str) and fuente.isdigit()
                and i + 1 < self.n and str(self.t[i + 1][0]).startswith("ret_")
                and self.t[i + 1][1] == obj)

    def _nom(self, x):
        x = str(x)
        if LIMPIAR_NOMBRES and not x.startswith(('"', "'")):
            x = x.replace("!", "")
        return x

    def _emit(self, instr):
        self.filas.append((self.etq_pend, instr, self.i + 1))
        self.etq_pend = []

    def _libre(self, excluir=()):
        ocupadas = {_fam(r) for r in self.loc.values()}
        for r in POOL:
            if _fam(r) not in ocupadas and _fam(r) not in excluir:
                return r
        raise ValueError("No hay registros disponibles para los temporales de esta expresión")

    def _cargar(self, temp):
        src = self.pend.pop(temp)
        reg = self._libre()
        self._emit(f"MOV {reg}, {self._nom(src)}")
        self.loc[temp] = reg

    def _asegurar(self, temp):
        if temp in self.pend:
            self._cargar(temp)
        elif temp not in self.loc:
            raise ValueError(f"Temporal sin definir: {temp}")

    def _liberar(self, x):
        if _es_temp(x):
            self.loc.pop(x, None)
            self.pend.pop(x, None)

    def _ampliar(self, temp):
        self._asegurar(temp)
        reg = self.loc[temp]

        if not _es8(reg):
            return reg

        familia = _fam(reg)

        bajo = familia + "L"
        alto = familia + "H"
        completo = familia + "X"

        if reg == alto:
            self._emit(f"MOV {bajo}, {alto}")

        self._emit(f"MOV {alto}, 0")

        self.loc[temp] = completo

        return completo

    def _fuente(self, x):
        if _es_temp(x):
            return self._ampliar(x)

        return self._nom(x)

    def _val(self, x):
        """(valor, es_registro) sin generar código."""
        if _es_temp(x):
            if x in self.pend:
                return self._nom(self.pend[x]), False
            if x in self.loc:
                return self.loc[x], True
            raise ValueError(f"Temporal sin definir: {x}")
        return self._nom(x), False

    def _despejar(self, fams, ignorar):
        """Mueve a otro registro los temporales ajenos que estorban a MUL/DIV (AX y BX)."""
        for t, r in list(self.loc.items()):
            if t in ignorar or _fam(r) not in fams:
                continue
            nuevo = _como(self._libre(excluir=fams), r)
            self._emit(f"MOV {nuevo}, {r}")
            self.loc[t] = nuevo

    def _intercambiar_si_cruzado(self, obj, fuente):
        a, ar = self._val(obj)
        b, br = self._val(fuente)
        if ar and br and _fam(a) == "B" and _fam(b) == "A":
            self._emit("XCHG AX, BX")
            for t in (obj, fuente):
                if t in self.loc:
                    self.loc[t] = _otra_fam(self.loc[t])

    def _asignar(self, obj, fuente):
        if _es_temp(obj):
            if _es_temp(fuente):
                self._asegurar(fuente)
                self.loc[obj] = self.loc.pop(fuente)
            else:
                self.loc.pop(obj, None)
                self.pend[obj] = fuente
        elif _es_temp(fuente):
            self._asegurar(fuente)
            reg = self.loc.pop(fuente)
            self._emit(f"MOV {self._nom(obj)}, {reg}")
        else:
            reg = self._libre()
            self._emit(f"MOV {reg}, {self._nom(fuente)}")
            self._emit(f"MOV {self._nom(obj)}, {reg}")

    def _sumar_restar(self, obj, fuente, op):
        reg = self._ampliar(obj)
        src = self._fuente(fuente)

        self._emit(f"{MNEMONICO[op]} {reg}, {src}")

        self._liberar(fuente)

    def _comparar(self, obj, fuente, op):
        reg = self._ampliar(obj)
        src = self._fuente(fuente)

        self._emit(f"CMP {reg}, {src}")

        self.ultimo_cmp = op
        self._liberar(obj)
        self._liberar(fuente)

    def _multiplicar(self, obj, fuente):
        self._despejar({"A", "B"}, {obj, fuente})
        self._intercambiar_si_cruzado(obj, fuente)
        a, ar = self._val(obj)
        b, br = self._val(fuente)
        mov_a = ("AL", _low(a) if ar else a)
        mov_b = ("BL", _low(b) if br else b)
        orden = [mov_b, mov_a] if (br and _fam(b) == "A") else [mov_a, mov_b]
        for dest, v in orden:
            if v != dest:
                self._emit(f"MOV {dest}, {v}")
        self._emit("MUL BL")
        self._liberar(fuente)
        self.pend.pop(obj, None)
        self.loc[obj] = "AX"

    def _dividir(self, obj, fuente, op):
        self._despejar({"A", "B"}, {obj, fuente})
        self._intercambiar_si_cruzado(obj, fuente)
        a, ar = self._val(obj)
        b, br = self._val(fuente)

        def dividendo():
            if not ar:
                self._emit(f"MOV AX, {a}")
            elif not _es8(a):
                if a != "AX":
                    self._emit(f"MOV AX, {a}")
            else:
                if a != "AL":
                    self._emit(f"MOV AL, {a}")
                self._emit("MOV AH, 0")

        def divisor():
            v = _low(b) if br else b
            if v != "BL":
                self._emit(f"MOV BL, {v}")

        if br and _fam(b) == "A":
            divisor(); dividendo()
        else:
            dividendo(); divisor()
        self._emit("DIV BL")
        self._liberar(fuente)
        self.pend.pop(obj, None)
        self.loc[obj] = "AL" if op == "/" else "AH"

    def _saltar(self, destino):
        self.usadas.add(destino)
        self._emit(f"JMP L{destino}")

    def _salto_true(self, destino):
        cc = SALTO_COND.get(self.ultimo_cmp)
        if cc is None:
            self._emit("; TRUE sin comparación previa")
            return
        sig = self.t[self.i + 1] if self.i + 1 < self.n else None
        if (FUSIONAR_SALTOS and sig and sig[1] == "FALSE" and isinstance(sig[2], int)
                and destino == self.i + 3 and (self.i + 2) not in self.destinos):
            self.usadas.add(sig[2])
            self._emit(f"{SALTO_INVERSO[cc]} L{sig[2]}")
            self.i += 1
        else:
            self.usadas.add(destino)
            self._emit(f"{cc} L{destino}")

    def generar(self):
        while self.i < self.n:
            ln = self.i + 1
            if ln in self.destinos:
                self.etq_pend.append(ln)
            obj, fuente, op, _ = self.t[self.i]

            if fuente in ("TRUE", "FALSE"):
                if fuente == "TRUE":
                    self._salto_true(op)
                elif isinstance(op, int):
                    self._saltar(op)
            elif op == "JMP":
                if isinstance(fuente, int):
                    self._saltar(fuente)
                elif isinstance(fuente, str):
                    self._emit(f"JMP {self._nom(fuente)}")
            elif op in SALTO_COND:
                self._comparar(obj, fuente, op)
            elif op == "=":
                if self._es_dir_retorno(self.i):
                    reg = self._libre()
                    self.usadas.add(int(fuente))
                    self._emit(f"MOV {reg}, OFFSET L{fuente}")
                    self._emit(f"MOV {self._nom(self.t[self.i + 1][0])}, {reg}")
                    self.i += 1
                else:
                    self._asignar(obj, fuente)
            elif op in MNEMONICO:
                self._sumar_restar(obj, fuente, op)
            elif op == "*":
                self._multiplicar(obj, fuente)
            elif op in ("/", "%"):
                self._dividir(obj, fuente, op)
            else:
                self._emit(f"; operador no soportado: {op}")
            self.i += 1

        for k in sorted(self.destinos):
            if k > self.n and k not in self.etq_pend:
                self.etq_pend.append(k)
        if self.etq_pend:
            self.i = self.n - 1
            self._emit("")

        nuevo = {viejo: k for k, viejo in enumerate(sorted(self.usadas), start=1)}

        def renumerar(instr):
            instr = re.sub(r"^([A-Z]{2,3}) L(\d+)$",
                           lambda m: f"{m.group(1)} {PREFIJO_ETIQUETA}{nuevo[int(m.group(2))]}", instr)
            return re.sub(r"OFFSET L(\d+)",
                          lambda m: f"OFFSET {PREFIJO_ETIQUETA}{nuevo[int(m.group(1))]}", instr)

        resultado = []
        for etqs, instr, tri in self.filas:
            etq = " ".join(f"{PREFIJO_ETIQUETA}{nuevo[k]}:" for k in etqs if k in self.usadas)
            resultado.append((etq, renumerar(instr), tri))
        return resultado


def generar_codigo_objeto(triplos):
    """triplos: lista de (obj, fuente, op, renglon). Devuelve [(etiqueta, instruccion, n_triplo)]."""
    return GeneradorObjeto(triplos).generar()