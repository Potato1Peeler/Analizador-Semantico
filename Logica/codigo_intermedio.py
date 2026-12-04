import re
from openpyxl import Workbook
from openpyxl.styles import Font

from Logica.optimizador import optimizar_codigo_muerto

try:
    from Logica.codigo_objeto import generar_codigo_objeto
except ImportError:
    from codigo_objeto import generar_codigo_objeto

try:
    from Logica.mirilla import aplicar_mirilla
except ImportError:
    from mirilla import aplicar_mirilla

try:
    from Logica.analizador import (
        reconocimiento, for_header, func_header, patron_return, declaracion_for, asignacion_for, patron_incremento_corto, patron_condicion, operando, tokenizar_expresion, validar_estructura_expresion, tokenizar_condicion, validar_estructura_condicion, llamada_funcion, expresion_regular_funcion, expresion_regular,
    )
except ImportError:
    from analizador import (
        reconocimiento, for_header, func_header, patron_return, declaracion_for, asignacion_for, patron_incremento_corto, patron_condicion, operando, tokenizar_expresion, validar_estructura_expresion, tokenizar_condicion, validar_estructura_condicion, llamada_funcion, expresion_regular_funcion, expresion_regular,
    )


PRECEDENCIA = {"*": 5, "/": 5, "%":5, "+": 4, "-": 4,
               "<": 3, ">": 3, "<=": 3, ">=": 3, "==": 3, "!=": 3,
               "&&": 2, "||": 1}
#PATRON_TOKEN = re.compile(rf"(?P<OPERANDO>{operando})|(?P<OPERADOR>[+\-*/])|(?P<ESPACIO>\s+)")

class Triplos:
    def __init__(self):
        self.triplos = []
        self.posfijos = []
        self.contador_temporales = 0
        self.libres = []
        self.funciones = {}
        self.renglon_actual = 0
        self.returns = []
    def _nuevo_temporal(self):
        if self.libres:
            self.libres.sort(key=lambda t: int(t[1:]))
            return self.libres.pop(0)
        self.contador_temporales +=1
        return f"T{self.contador_temporales}"

    def _liberar(self, temporal):
        self.libres.append(temporal)
    def _es_temporal(self, texto):
        return re.fullmatch(r"T\d+", texto) is not None
    def _emitir(self, objeto, fuente, operador):
        self.triplos.append((objeto, fuente, operador, self.renglon_actual))
    def siguiente_fila(self):
        return len(self.triplos) + 1
    def parchear(self, indices, destino):
        for i in indices:
            objeto, fuente, _, renglon = self.triplos[i]
            self.triplos[i] = (objeto, fuente, destino, renglon)
    def _tokenizador(self, valor):
        tokens = tokenizar_expresion(valor)
        if tokens is None or validar_estructura_expresion(tokens):
            raise ValueError(f"Expresión invalida: {valor}")
        return tokens
    def _a_posfija(self, tokens):
        salida = []
        pila_ops = []
        for tipo, texto in tokens:
            if tipo == "OPERANDO":
                salida.append((tipo, texto))
            elif texto == "(":
                pila_ops.append(texto)
            elif texto == ")":
                while pila_ops and pila_ops[-1] != "(":
                    salida.append(("OPERADOR", pila_ops.pop()))
                pila_ops.pop()
            else:
                while pila_ops and pila_ops[-1] != "(" and PRECEDENCIA[pila_ops[-1]] >= PRECEDENCIA[texto]:
                    salida.append(("OPERADOR", pila_ops.pop()))
                pila_ops.append(texto)
        while pila_ops:
            salida.append(("OPERADOR", pila_ops.pop()))
        return salida
    def _generar_desde_posfija(self, posfija):
           pila = []
           for tipo, texto in posfija:
               if tipo == "OPERANDO":
                   pila.append(texto)
                   continue
               derecho = pila.pop()
               izquierdo = pila.pop()

               if self._es_temporal(izquierdo):
                   resultado = izquierdo
                   self._emitir(resultado, derecho, texto)
               else:
                   resultado = self._nuevo_temporal()
                   self._emitir(resultado, izquierdo, "=")
                   self._emitir(resultado, derecho, texto)
               if self._es_temporal(derecho):
                   self._liberar(derecho)
               pila.append(resultado)
           return pila.pop()

    def _evaluar_parentesis_primero(self, tokens):
        while True:
            inicio =-1
            for i, (tipo, texto) in enumerate(tokens):
                if texto == "(":
                    inicio = i
                    break
            if inicio == -1:
                break

            balance = 1
            fin = -1
            for i in range(inicio +1, len(tokens)):
                if tokens[i][1] == "(":
                    balance +=1
                elif tokens[i][1] == ")":
                    balance -=1
                    if balance == 0:
                        fin = i
                        break
            if fin == -1:
                break

            sub_tokens = tokens[inicio + 1 : fin]
            if sub_tokens:
                posfija_sub = self._a_posfija(sub_tokens)
                temporal = self._generar_desde_posfija(posfija_sub)

                tokens = tokens[:inicio] + [("OPERANDO", temporal)] + tokens[fin + 1:]
            else:
                tokens = tokens[:inicio] + tokens[fin +1:]
        return tokens


    def parchear_salto(self, indices, destino):
        for i in indices:
            objeto, _, operador, renglon = self.triplos[i]
            self.triplos[i] = (objeto, destino ,operador, renglon)

    def iniciar_funcion(self, nombre, dinamico, parametros):
        self._emitir("", None, "JMP")
        self.funciones[nombre] = {
            "salto_inicial": len(self.triplos) -1,
            "inicio": self.siguiente_fila(),
            "slot": None,
            "fin_jmp": None,
            "dinamico": dinamico,
            "ret_var": f"ret_{nombre}",
            "parametros": parametros,
            "renglon": self.renglon_actual,
        }
    def registrar_return(self, renglon, nombre_funcion, valor):
        info = self.funciones[nombre_funcion]
        if re.fullmatch(expresion_regular, valor):
            info["slot"] = valor
        else:
            self.traducir_asignacion(renglon, nombre_funcion, valor)
            info["slot"] = nombre_funcion
        self.returns.append((renglon, nombre_funcion))

    def cerrar_funcion(self, nombre):
        info  = self.funciones[nombre]
        if info["slot"] is None:
            info["slot"] = nombre
        if info["dinamico"]:
            self._emitir("", info["ret_var"], "JMP")
        else:
            self._emitir("", None, "JMP")
        info["fin_jmp"] = len(self.triplos) - 1
        self.parchear_salto([info["salto_inicial"]], self.siguiente_fila())

    def emitir_llamada(self, nombre, args_str):
        info = self.funciones.get(nombre)
        if info is None:
            raise ValueError(f"Funcion no valida: {nombre}")
        args = [a.strip() for a in args_str.split(",")] if args_str.strip() else []
        params = info.get("parametros", [])        

        for arg, param in zip(args, params):
            resultado_arg = self.traducir_expresion(arg)
            if not self._es_temporal(resultado_arg):
                temporal = self._nuevo_temporal()
                self._emitir(temporal, resultado_arg, "=")
                resultado_arg = temporal

            self._emitir(param, resultado_arg, "=")
            self._liberar(resultado_arg)

        if info["dinamico"]:
            fila_retorno = self.siguiente_fila() + 3
            temporal = self._nuevo_temporal()
            self._emitir(temporal, str(fila_retorno), "=")
            self._emitir(info["ret_var"], temporal, "=")
            self._liberar(temporal)
            self._emitir("", info["inicio"], "JMP")
        else:
            self._emitir("", info["inicio"], "JMP")
            if info["fin_jmp"] is not None:
                self.parchear_salto([info["fin_jmp"]], self.siguiente_fila())
        return info["slot"] if info["slot"] is not None else nombre

    def _resolver_operando(self, texto):
        if re.fullmatch(llamada_funcion, texto):
            m = re.match(rf"({expresion_regular_funcion})\s*\((.*?)\)", texto)
            return self.emitir_llamada(m.group(1), m.group(2))        
        return texto

    def _resolver_llamadas(self, tokens):
        return [(tipo, self._resolver_operando(texto) if tipo == "OPERANDO" else texto) for tipo, texto in tokens]

    def traducir_llamada(self, renglon, nombre, arg_str):
        self.emitir_llamada(nombre, arg_str) 

    def traducir_asignacion(self, renglon, destino, valor):
        tokens = self._tokenizador(valor)
        posfija_original = self._a_posfija(tokens)
        tokens = self._resolver_llamadas(tokens)
        tokens = self._evaluar_parentesis_primero(tokens)
        posfija = self._a_posfija(self._resolver_llamadas(tokens))
        resultado = self._generar_desde_posfija(posfija)
        if not self._es_temporal(resultado):
            temporal = self._nuevo_temporal()
            self._emitir(temporal, resultado, "=")
            resultado = temporal
        self._emitir(destino, resultado, "=")
        self._liberar(resultado)
        texto_posfijo = " ".join(t for _, t in posfija_original)
        self.posfijos.append((renglon, f"{destino} = {valor}", f"{destino} {texto_posfijo} ="))


    def traducir_condicion(self, renglon, texto_condicion):
        tokens = tokenizar_condicion(texto_condicion)
        if validar_estructura_condicion(tokens):
            raise ValueError(f"Condicion invalida: {texto_condicion}")
        posfija = self._a_posfija(tokens)

        pila = []
        for tipo, texto in posfija:
            if tipo == "OPERANDO":
                pila.append(texto)
            elif texto in ("&&", "||"):
                der = pila.pop()
                izq = pila.pop()
                if texto == "&&":
                    self.parchear(izq["verdaderos"], der["inicio"])
                    pila.append({"inicio": izq["inicio"],
                                 "verdaderos": der["verdaderos"],
                                 "falsos": izq["falsos"] + der["falsos"]})
                else:
                    self.parchear(izq["falsos"], der["inicio"])
                    pila.append({"inicio": izq["inicio"],
                                 "verdaderos": izq["verdaderos"] + der["verdaderos"],
                                 "falsos": der["falsos"]})
            else:
                der = pila.pop()
                izq = pila.pop()
                inicio = self.siguiente_fila()
                izq = self._resolver_operando(izq)
                der = self._resolver_operando(der)
                temporal = self._nuevo_temporal()
                self._emitir(temporal, izq, "=")
                self._emitir(temporal, der, texto)
                self._emitir("", "TRUE", None)
                fila_true = len(self.triplos) - 1
                self._emitir("", "FALSE", None)
                fila_false = len(self.triplos) - 1
                self._liberar(temporal)
                pila.append({"inicio": inicio, "verdaderos": [fila_true], "falsos": [fila_false]})
        texto_posfijo = " ".join(t for _, t in posfija)
        self.posfijos.append((renglon, texto_condicion, texto_posfijo))
        return pila.pop()
    
    def traducir_expresion(self, valor):
        tokens = self._tokenizador(valor)
        tokens = self._resolver_llamadas(tokens)
        tokens = self._evaluar_parentesis_primero(tokens)
        posfija = self._a_posfija(self._resolver_llamadas(tokens))
        return self._generar_desde_posfija(posfija)
        
def _abrir_for(gen, renglon, m_for):
    init_texto, cond_texto, incr_texto = m_for.group(1), m_for.group(2), m_for.group(3)

    m_init = re.match(declaracion_for, init_texto)
    if m_init:
        gen.traducir_asignacion(renglon, m_init.group(2), m_init.group(3))

    inicio_cond = gen.siguiente_fila()
    fragmento = gen.traducir_condicion(renglon, cond_texto)
    gen.parchear(fragmento["verdaderos"], gen.siguiente_fila())

    return {"renglon": renglon, "incr_texto": incr_texto,
            "inicio_cond": inicio_cond , "falsos": fragmento["falsos"]}

def _cerrar_for(gen, ctx):
    renglon, incr_texto = ctx["renglon"], ctx["incr_texto"]

    m_corto = re.match(patron_incremento_corto, incr_texto)
    if m_corto:
        nombre, op = m_corto.group(1), m_corto.group(2)
        gen.traducir_asignacion(renglon, nombre, f"{nombre} {'+' if op == '++' else '-'} 1")
    else:
        m_larga = re.match(asignacion_for, incr_texto)
        if m_larga:
            gen.traducir_asignacion(renglon, m_larga.group(1), m_larga.group(2))

    gen._emitir("", ctx["inicio_cond"], "JMP")
    gen.parchear(ctx["falsos"], gen.siguiente_fila())


def _escribir_fila(hoja, fila, valores, negrita = False):
    for col, valor in enumerate(valores, start=1):
        if valor == "":
            valor = None
        celda = hoja.cell(row =fila, column=col, value=valor)
        if isinstance(valor, str):
            celda.data_type ="s"
        if negrita:
            celda.font=Font(bold=True)

def guardar_excel(gen, ruta_excel, codigo_original):
    wb = Workbook()

    triplos_opt = optimizar_codigo_muerto(gen.triplos)
    
    hoja_opt = wb.active
    hoja_opt.title = "Triplo Optimizado"
    _escribir_fila(hoja_opt, 1, ["#", "Dato objeto", "Dato fuente", "Operador"], negrita=True)
    
    for i, (objeto, fuente, operador, _) in enumerate(triplos_opt, start=1):
        _escribir_fila(hoja_opt, i + 1, [i, objeto, fuente, operador])
        
    for letra, ancho in zip("ABCD", (6, 16, 16, 10)):
        hoja_opt.column_dimensions[letra].width = ancho

    hoja_cod = wb.create_sheet("Codigo Fuente Optimizado")
    _escribir_fila(hoja_cod, 1, ["#", "Código Optimizado"], negrita=True)
    
    renglones_vivos = {t[3] for t in triplos_opt if t[3] > 0}
    lineas_originales = codigo_original.splitlines()

    for info in gen.funciones.values():
        renglones_vivos.add(info["renglon"])

    for renglon_ret, nombre_fn in gen.returns:
        renglones_vivos.add(renglon_ret)

    pila = []

    for i, linea in enumerate(lineas_originales, start=1):
        ls = linea.strip()

        if re.match(for_header, ls) or re.match(func_header, ls):
            pila.append(i)

        elif ls == "}" and pila:
            inicio = pila.pop()

            if inicio in renglones_vivos:
                renglones_vivos.add(i)
            else:
                renglones_vivos.discard(i)

    nombres_necesarios = set()

    for i in renglones_vivos:
        sin_cadenas = re.sub(
            r'"[^"]*"', ' ', lineas_originales[i - 1]
        )

        nombres_necesarios.update(
            re.findall(expresion_regular, sin_cadenas)
        )

    fila_excel = 2
    contador_lineas = 1
    pila = []

    for i, linea in enumerate(lineas_originales, start=1):
        ls = linea.strip()

        if re.match(for_header, ls) or re.match(func_header, ls):
            pila.append(i in renglones_vivos)

        if pila and not all(pila):
            if ls == "}":
                pila.pop()
            continue

        if ls == "}" and pila:
            pila.pop()

        resultado = reconocimiento(ls)

        if i not in renglones_vivos:

            if resultado[0] == "Declaracion":
                _, tipo, nombre, valor = resultado

                if nombre not in nombres_necesarios:
                    continue

                ls = f"{tipo} {nombre};"

            elif resultado[0] == "DeclaracionMultiple":
                _, tipo, lista = resultado

                nombres = [n.strip() for n in lista.split(",")]

                necesarios = [
                    n for n in nombres
                    if n in nombres_necesarios
                ]

                if not necesarios:
                    continue

                ls = f"{tipo} {', '.join(necesarios)};"

            else:
                continue

        _escribir_fila(
            hoja_cod, fila_excel, [contador_lineas, ls]
        )

        fila_excel += 1
        contador_lineas += 1
            
    hoja_cod.column_dimensions["A"].width = 12
    hoja_cod.column_dimensions["B"].width = 50

    hoja_obj = wb.create_sheet("Codigo Objeto")
    _escribir_fila(hoja_obj, 1, ["#", "Etiqueta", "Instrucción"], negrita=True)
    try:
        for i, (etiqueta, instruccion, _) in enumerate(generar_codigo_objeto(triplos_opt), start=1):
            _escribir_fila(hoja_obj, i + 1, [i, etiqueta, instruccion])
    except ValueError as e:
        _escribir_fila(hoja_obj, 2, ["", "", f"ERROR: {e}"])
    for letra, ancho in zip("ABC", (6, 12, 26)):
        hoja_obj.column_dimensions[letra].width = ancho

    try:
        wb.save(ruta_excel)
    except PermissionError:
        raise PermissionError("El archivo de Excel está abierto. Ciérralo para poder generar el nuevo código.")

def generar_codigo_intermedio(codigo, tabla_errores=None, ruta_excel="codigo_intermedio.xlsx", solo_si_sin_errores=False):
    errores = tabla_errores.tabla_err() if tabla_errores else []
    if errores and solo_si_sin_errores:
        return None
    # lineas_con_error = {e.linea for e in errores}

    codigo, _cambios_mirilla = aplicar_mirilla(codigo)   # optimización de mirilla sobre el código fuente
    lineas = codigo.splitlines()
    conteo_llamadas = {}
    for l in lineas:
        m = re.match(func_header, l.strip())
        if m:
            conteo_llamadas[m.group(2)] = 0
    for nombre in conteo_llamadas:
        patron = re.escape(nombre) + r"\s*\(.*?\)"
        conteo_llamadas[nombre] = sum(len(re.findall(patron, l)) for l in lineas if not re.match(func_header, l.strip()))
    gen= Triplos()
    pila_bloques = []

    for renglon, linea in enumerate(lineas, start = 1):
        ls = linea.strip()
        gen.renglon_actual = renglon
        en_omision = any(b["omitido"] or b.get("muerto") for b in pila_bloques)
        #traducir = renglon not in lineas_con_error and not en_omision
        traducir = not en_omision

        m_for = re.match(for_header, ls)
        if m_for:
            if traducir:
                pila_bloques.append({"tipo": "for", "omitido": False, "ctx": _abrir_for(gen, renglon, m_for)})   
            else:
                pila_bloques.append({"tipo": "for", "omitido": True, "ctx": None})
            continue
        m_func = re.match(func_header, ls)
        if m_func:
            nombre = m_func.group(2)
            parms_str = m_func.group(3).strip()
            parms_nombres = []
            if parms_str:
                for p in parms_str.split(","):
                    m_p = re.match(rf"^(ETR|RN|CDNC)\s+({expresion_regular})$", p.strip())
                    if m_p:
                        parms_nombres.append(m_p.group(2))
            if traducir:
                gen.iniciar_funcion(nombre, conteo_llamadas.get(nombre, 0) > 1, parms_nombres)
                pila_bloques.append({"tipo": "funcion", "omitido": False, "ctx": nombre, "muerto": False})
            else:
                pila_bloques.append({"tipo": "funcion", "omitido": True, "ctx": None})
            continue
        if ls == "}":
            if pila_bloques:
                bloque = pila_bloques.pop()
                if bloque["omitido"]:
                    pass
                elif bloque["tipo"] == "for":
                    _cerrar_for(gen, bloque["ctx"])
                elif bloque["tipo"] == "funcion":
                    gen.cerrar_funcion(bloque["ctx"])
            continue

        m_return = re.match(patron_return, ls)
        if m_return:
            if traducir:
                for bloque in reversed(pila_bloques):
                    if bloque["tipo"] == "funcion":
                        try:
                            gen.registrar_return(renglon, bloque["ctx"], m_return.group(1))
                            bloque["muerto"] = True
                        except ValueError:
                            pass
                        break
            continue
        if not traducir:
            continue
        resultado = reconocimiento(linea)
        try:
            if resultado[0] == "Declaracion":
                _, _tipo, nombre, valor = resultado
                gen.traducir_asignacion(renglon, nombre, valor)
            elif resultado[0] == "Asignacion":
                _, nombre, valor = resultado
                gen.traducir_asignacion(renglon, nombre, valor)
            elif resultado[0] == "LlamadaFuncion":
                _, nombre, args_str = resultado
                gen.traducir_llamada(renglon, nombre, args_str) 
        except ValueError:
            continue

    guardar_excel(gen, ruta_excel, codigo)
    return ruta_excel