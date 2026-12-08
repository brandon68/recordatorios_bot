import pandas as pd
import csv
from telegram import Update
from telegram.ext import (
    ApplicationBuilder,
    CommandHandler,
    ContextTypes,
    CallbackQueryHandler,
    ConversationHandler,
    MessageHandler,
    filters
)

from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup
)
from zoneinfo import ZoneInfo
from datetime import datetime, time
import nest_asyncio
import os

nest_asyncio.apply()

# =========================
# CONFIG
# =========================

TOKEN = os.getenv("TOKEN", "7119344534:AAFqQFvCEvroXR2F_zHmYhPGlt7PdeMVqH8")
CHAT_ID = int(os.getenv("CHAT_ID", "5504611412"))
CSV_FILE = "/data/clientes.csv"

# =========================
# ESTADOS DE CONVERSACIÓN
# =========================

(
    NOMBRE,
    SERVICIO,
    CUENTA,
    DIAS,
    FECHA,
    CONFIRMAR,

    MOD_NOMBRE,
    MOD_FACTURA,
    MOD_ACCION,
    MOD_DIAS,
    MOD_CUENTA,
    MOD_FECHA,
    MOD_SERVICIO,
    MOD_CLIENTE,

    # Nuevos estados para stock interactivo
    STOCK_SERVICIO,
    STOCK_CUENTAS,

    # Estados para venta directa desde stock con un clic
    VENTA_STOCK_CLIENTE,
    VENTA_STOCK_DIAS

) = range(18)

# Datos temporales de la conversación
datos_cliente = {}
datos_stock = {}
datos_venta_stock = {}

# =========================
# RESTRICCIÓN DE ACCESO POR CHAT_ID
# =========================

def es_chat_autorizado(update: Update) -> bool:
    chat = update.effective_chat
    if not chat:
        return False
    return int(chat.id) == int(CHAT_ID)

async def bloquear_no_autorizado(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.callback_query:
        try:
            await update.callback_query.answer("Acceso restringido.", show_alert=False)
        except Exception:
            pass

def formatear_mensaje_cliente(factura, nombre, fecha, dias, servicio, cuenta):
    fecha_inicio = str(fecha)
    try:
        dias_num = int(dias)
        fecha_venc = (pd.Timestamp(fecha_inicio) + pd.Timedelta(days=dias_num)).strftime("%Y-%m-%d")
    except Exception:
        fecha_venc = "N/A"

    return (
        "📋 MENSAJE PARA EL CLIENTE\n\n"
        f"🧾 Factura: {factura}\n"
        f"📺 Servicio: {servicio}\n"
        f"🔑 Cuenta: {cuenta}\n"
        f"📅 Inicio: {fecha_inicio}\n"
        f"⏳ Duración: {dias} días\n"
        f"📆 Vencimiento: {fecha_venc}"
    )

def formatear_cuenta_compartida(cuenta, df):
    cuenta_str = str(cuenta)
    clave = cuenta_str.strip().lower()
    if not clave or df.empty or "Cuenta" not in df.columns:
        return cuenta_str
    total_misma_cuenta = int(
        (df["Cuenta"].astype(str).str.strip().str.lower() == clave).sum()
    )
    if total_misma_cuenta >= 2:
        return f"{cuenta_str} ({total_misma_cuenta})"
    return cuenta_str

# =========================
# CREAR CSV SI NO EXISTE
# =========================

if not os.path.exists(CSV_FILE):
    with open(CSV_FILE, mode="w", newline="", encoding="utf-8-sig") as file:
        writer = csv.writer(file)

        writer.writerow([
            "Factura",
            "Cliente",
            "Fecha_Emision",
            "Dias",
            "Servicio",
            "Cuenta"
        ])

# =========================
# LEER DATOS
# =========================

def leer_datos():

    df = pd.read_csv(CSV_FILE)

    if df.empty:
        return df

    # Limpiar columnas
    df.columns = [str(col).strip() for col in df.columns]

    # Convertir fecha
    df["Fecha_Emision"] = pd.to_datetime(
        df["Fecha_Emision"],
        errors="coerce"
    )

    # Convertir días
    df["Dias"] = pd.to_numeric(
        df["Dias"],
        errors="coerce"
    )

    # Calcular vencimiento
    df["Fecha_Vencimiento"] = (
        df["Fecha_Emision"] +
        pd.to_timedelta(df["Dias"], unit="D")
    )

    hoy = pd.Timestamp.now().normalize()

    # Calcular días restantes
    df["Dias_Restantes"] = (
        df["Fecha_Vencimiento"] - hoy
    ).dt.days

    # Crear alertas
    def generar_alerta(dias):

        if pd.isna(dias):
            return "SIN FECHA"

        if dias < 0:
            return f"❌ VENCIDO hace {abs(dias)} días"

        elif dias <= 3:
            return f"⚠️ FALTAN {dias} días"

        else:
            return f"✅ Faltan {dias} días"

    df["Alerta"] = df["Dias_Restantes"].apply(generar_alerta)

    return df

# =========================
# CONFIGURACIÓN Y ARCHIVO DE STOCK
# =========================

STOCK_CSV = "/data/stock.csv"

# Crear stock.csv si no existe
if not os.path.exists(STOCK_CSV):
    with open(STOCK_CSV, mode="w", newline="", encoding="utf-8-sig") as file:
        writer = csv.writer(file)
        writer.writerow([
            "ID_Stock",
            "Servicio",
            "Cuenta",
            "Estado",
            "Fecha_Ingreso"
        ])

# Leer stock
def leer_stock():
    if not os.path.exists(STOCK_CSV):
        return pd.DataFrame()
    df = pd.read_csv(STOCK_CSV)
    if df.empty:
        return df
    df.columns = [str(col).strip() for col in df.columns]
    return df

# Borrar automáticamente del stock cuentas que ya estén en algún cliente activo
def limpiar_stock_cuentas_activas():
    if not os.path.exists(STOCK_CSV) or not os.path.exists(CSV_FILE):
        return 0

    df_clientes = leer_datos()
    if df_clientes.empty or "Cuenta" not in df_clientes.columns or "Dias_Restantes" not in df_clientes.columns:
        return 0

    activos = df_clientes[df_clientes["Dias_Restantes"] >= 0]
    cuentas_activas = {
        str(c).strip().lower()
        for c in activos["Cuenta"].dropna()
        if str(c).strip()
    }
    if not cuentas_activas:
        return 0

    df_stock = leer_stock()
    if df_stock.empty or "Cuenta" not in df_stock.columns:
        return 0

    mask_borrar = df_stock["Cuenta"].astype(str).str.strip().str.lower().isin(cuentas_activas)
    borradas = int(mask_borrar.sum())
    if borradas > 0:
        df_filtrado = df_stock[~mask_borrar]
        df_filtrado.to_csv(STOCK_CSV, index=False, encoding="utf-8-sig")

    return borradas

# Generar ID de Stock incremental
def generar_id_stock():
    df = leer_stock()
    if df.empty or "ID_Stock" not in df.columns:
        return "STK_001"
    
    numeros = []
    for item in df["ID_Stock"]:
        try:
            num = int(str(item).replace("STK_", ""))
            numeros.append(num)
        except:
            pass
            
    if not numeros:
        return "STK_001"
        
    nuevo = max(numeros) + 1
    return f"STK_{str(nuevo).zfill(3)}"

# =========================
# COMANDOS DE STOCK
# =========================

# 1. Ver Stock disponible: /stock
async def ver_stock(update: Update, context: ContextTypes.DEFAULT_TYPE):
    limpiar_stock_cuentas_activas()
    df = leer_stock()
    
    if df.empty:
        await update.message.reply_text("📦 El stock está completamente vacío.")
        return

    disponibles = df[df["Estado"] == "Disponible"]
    
    if disponibles.empty:
        await update.message.reply_text("❌ No hay cuentas disponibles para vender.")
        return

    mensaje = "📦 **STOCK DISPONIBLE PARA VENTA**\n\n"
    
    for _, row in disponibles.iterrows():
        mensaje += (
            f"🆔 `{row['ID_Stock']}`\n"
            f"📺 **Servicio:** {row['Servicio']}\n"
            f"🔑 **Cuenta/Clave:** `{row['Cuenta']}`\n"
            f"📅 **Ingreso:** {row['Fecha_Ingreso']}\n"
            f"-----------------------------\n"
        )

    await update.message.reply_text(mensaje, parse_mode="Markdown")

# 2. Agregar a Stock: /addstock Servicio | Correo / Contraseña
async def add_stock(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        texto = " ".join(context.args)
        partes = [x.strip() for x in texto.split("|")]

        if len(partes) != 2:
            await update.message.reply_text(
                "⚠️ **Formato incorrecto:**\n"
                "Usa:\n`/addstock Servicio | Correo / Contraseña`\n\n"
                "**Ejemplo:**\n"
                "`/addstock Netflix | correo@gmail.com / clave123`"
            )
            return

        servicio, cuenta = partes
        id_stock = generar_id_stock()
        fecha_ingreso = datetime.now(ZoneInfo("America/Mexico_City")).strftime("%Y-%m-%d")

        with open(STOCK_CSV, mode="a", newline="", encoding="utf-8-sig") as file:
            writer = csv.writer(file)
            writer.writerow([
                id_stock,
                servicio,
                cuenta,
                "Disponible",
                fecha_ingreso
            ])

        limpiar_stock_cuentas_activas()

        await update.message.reply_text(
            f"✅ **Stock guardado correctamente**\n\n"
            f"🆔 `{id_stock}`\n"
            f"📺 **Servicio:** {servicio}\n"
            f"🔑 **Cuenta:** {cuenta}\n"
            f"📅 **Fecha:** {fecha_ingreso}",
            parse_mode="Markdown"
        )

    except Exception as e:
        await update.message.reply_text(f"❌ Error al agregar a stock: {e}")

# 3. Vender Stock: /vender ID_Stock | Cliente | Días
async def vender_stock(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        texto = " ".join(context.args)
        partes = [x.strip() for x in texto.split("|")]

        if len(partes) != 3:
            await update.message.reply_text(
                "⚠️ **Formato incorrecto:**\n"
                "Usa:\n`/vender ID_Stock | Nombre Cliente | Días`\n\n"
                "**Ejemplo:**\n"
                "`/vender STK_001 | Juan Pérez | 30`"
            )
            return

        id_stock, cliente, dias = partes
        dias = int(dias)

        df_stock = leer_stock()
        
        # Buscar en stock que esté disponible
        indice = df_stock[
            (df_stock["ID_Stock"] == id_stock) & 
            (df_stock["Estado"] == "Disponible")
        ].index

        if len(indice) == 0:
            await update.message.reply_text("❌ El ID de stock no existe o ya fue vendido.")
            return

        i = indice[0]
        row_stock = df_stock.loc[i]

        # A. Registrar en clientes.csv
        factura = generar_factura()
        fecha_hoy = datetime.now(ZoneInfo("America/Mexico_City")).strftime("%Y-%m-%d")

        guardar_cliente(
            factura=factura,
            nombre=cliente,
            fecha=fecha_hoy,
            dias=dias,
            servicio=row_stock["Servicio"],
            cuenta=row_stock["Cuenta"]
        )

        # B. Marcar como vendido en stock.csv y limpiar cuentas activas duplicadas
        df_stock = leer_stock()
        idx_vendido = df_stock[df_stock["ID_Stock"] == id_stock].index
        if len(idx_vendido) > 0:
            df_stock.at[idx_vendido[0], "Estado"] = "Vendido"
            df_stock.to_csv(STOCK_CSV, index=False, encoding="utf-8-sig")
        limpiar_stock_cuentas_activas()

        await update.message.reply_text(
            f"🎉 **¡VENTA REGISTRADA EXITOSAMENTE!**\n\n"
            f"🧾 **Factura:** {factura}\n"
            f"👤 **Cliente:** {cliente}\n"
            f"📺 **Servicio:** {row_stock['Servicio']}\n"
            f"🔑 **Cuenta/Clave:** `{row_stock['Cuenta']}`\n"
            f"⏳ **Días contratados:** {dias}\n"
            f"📅 **Inicio:** {fecha_hoy}",
            parse_mode="Markdown"
        )
        await update.message.reply_text(
            formatear_mensaje_cliente(
                factura=factura,
                nombre=cliente,
                fecha=fecha_hoy,
                dias=dias,
                servicio=row_stock["Servicio"],
                cuenta=row_stock["Cuenta"]
            )
        )

    except Exception as e:
        await update.message.reply_text(f"❌ Error al procesar la venta: {e}")

# =========================
# VENTA CON UN CLIC DESDE STOCK
# =========================

async def iniciar_venta_stock_clic(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    id_stock = query.data.replace("vender_stk_", "", 1).strip()
    df_stock = leer_stock()
    disponibles = df_stock[
        (df_stock["ID_Stock"].astype(str).str.strip() == id_stock)
        & (df_stock["Estado"] == "Disponible")
    ]

    if disponibles.empty:
        await query.message.reply_text("❌ Esa cuenta ya no está disponible en el stock.")
        return ConversationHandler.END

    fila = disponibles.iloc[0]
    datos_venta_stock.clear()
    datos_venta_stock["id_stock"] = str(fila["ID_Stock"]).strip()
    datos_venta_stock["servicio"] = str(fila["Servicio"]).strip()
    datos_venta_stock["cuenta"] = str(fila["Cuenta"]).strip()

    await query.message.reply_text(
        f"🛒 Vender {datos_venta_stock['id_stock']} ({datos_venta_stock['servicio']})\n"
        f"🔑 Cuenta: {datos_venta_stock['cuenta']}\n\n"
        "👤 Escribe el nombre del cliente:"
    )
    return VENTA_STOCK_CLIENTE

async def recibir_cliente_venta_stock(update: Update, context: ContextTypes.DEFAULT_TYPE):
    cliente = update.message.text.strip()
    if not cliente:
        await update.message.reply_text("❌ Escribe un nombre de cliente válido.")
        return VENTA_STOCK_CLIENTE

    datos_venta_stock["cliente"] = cliente
    teclado_dias = [
        [
            InlineKeyboardButton("15 días", callback_data="vsdias_15"),
            InlineKeyboardButton("30 días", callback_data="vsdias_30"),
        ],
        [
            InlineKeyboardButton("60 días", callback_data="vsdias_60"),
            InlineKeyboardButton("90 días", callback_data="vsdias_90"),
        ]
    ]
    await update.message.reply_text(
        "⏳ Escribe la cantidad de días o elige una opción:",
        reply_markup=InlineKeyboardMarkup(teclado_dias)
    )
    return VENTA_STOCK_DIAS

async def _completar_venta_stock_clic(reply_func, dias: int):
    id_stock = datos_venta_stock.get("id_stock")
    cliente = datos_venta_stock.get("cliente")
    servicio = datos_venta_stock.get("servicio")
    cuenta = datos_venta_stock.get("cuenta")

    if not id_stock or not cliente:
        await reply_func("❌ No hay una venta de stock en curso. Vuelve a empezar con /start.")
        datos_venta_stock.clear()
        return ConversationHandler.END

    df_stock = leer_stock()
    indice = df_stock[
        (df_stock["ID_Stock"].astype(str).str.strip() == id_stock)
        & (df_stock["Estado"] == "Disponible")
    ].index

    if len(indice) == 0:
        await reply_func("❌ Esa cuenta ya no está disponible en el stock.")
        datos_venta_stock.clear()
        return ConversationHandler.END

    i = indice[0]
    factura = generar_factura()
    fecha_hoy = datetime.now(ZoneInfo("America/Mexico_City")).strftime("%Y-%m-%d")

    guardar_cliente(
        factura=factura,
        nombre=cliente,
        fecha=fecha_hoy,
        dias=dias,
        servicio=servicio,
        cuenta=cuenta
    )

    df_stock = leer_stock()
    idx_vendido = df_stock[df_stock["ID_Stock"].astype(str).str.strip() == id_stock].index
    if len(idx_vendido) > 0:
        df_stock.at[idx_vendido[0], "Estado"] = "Vendido"
        df_stock.to_csv(STOCK_CSV, index=False, encoding="utf-8-sig")
    limpiar_stock_cuentas_activas()

    await reply_func(
        "🎉 ¡VENTA REGISTRADA EXITOSAMENTE!\n\n"
        f"🧾 Factura: {factura}\n"
        f"👤 Cliente: {cliente}\n"
        f"📺 Servicio: {servicio}\n"
        f"🔑 Cuenta/Clave: {cuenta}\n"
        f"⏳ Días contratados: {dias}\n"
        f"📅 Inicio: {fecha_hoy}"
    )
    await reply_func(
        formatear_mensaje_cliente(
            factura=factura,
            nombre=cliente,
            fecha=fecha_hoy,
            dias=dias,
            servicio=servicio,
            cuenta=cuenta
        )
    )

    datos_venta_stock.clear()
    return ConversationHandler.END

async def recibir_dias_venta_stock_texto(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        dias = int(update.message.text.strip())
        if dias <= 0:
            raise ValueError
    except ValueError:
        await update.message.reply_text("❌ Escribe solamente un número de días válido (ejemplo: 30).")
        return VENTA_STOCK_DIAS

    return await _completar_venta_stock_clic(update.message.reply_text, dias)

async def recibir_dias_venta_stock_boton(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    try:
        dias = int(query.data.replace("vsdias_", "", 1))
    except ValueError:
        await query.message.reply_text("❌ Cantidad de días inválida.")
        return VENTA_STOCK_DIAS

    return await _completar_venta_stock_clic(query.message.reply_text, dias)

# =========================
# FLUJO INTERACTIVO DE STOCK MASIVO
# =========================

async def iniciar_agregar_stock(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    await query.message.reply_text(
        "📺 **Paso 1/2:** Escribe el nombre del servicio para estas cuentas:\n\n"
        "Ejemplo:\n"
        "Netflix"
    )
    return STOCK_SERVICIO

async def recibir_servicio_stock(update: Update, context: ContextTypes.DEFAULT_TYPE):
    datos_stock["servicio"] = update.message.text.strip()

    query_msg = await update.message.reply_text(
        "🔑 **Paso 2/2:** Pega tu lista de cuentas.\n\n"
        "Puedes mandar **muchas cuentas línea por línea**:\n\n"
        "Ejemplo:\n"
        "`alejandra.muro1930@gmail.com:Neutron17`\n"
        "`andresjuarez901@gmail.com:andresjuarezsan`",
        parse_mode="Markdown"
    )
    return STOCK_CUENTAS

async def recibir_cuentas_stock(update: Update, context: ContextTypes.DEFAULT_TYPE):
    texto_largo = update.message.text
    servicio = datos_stock.get("servicio", "General")
    
    lineas = texto_largo.split("\n")
    agregadas = 0
    errores = 0

    fecha_ingreso = datetime.now(ZoneInfo("America/Mexico_City")).strftime("%Y-%m-%d")

    for linea in lineas:
        linea = linea.strip()
        if not linea:
            continue

        id_stock = generar_id_stock()
        
        try:
            with open(STOCK_CSV, mode="a", newline="", encoding="utf-8-sig") as file:
                writer = csv.writer(file)
                writer.writerow([
                    id_stock,
                    servicio,
                    linea,
                    "Disponible",
                    fecha_ingreso
                ])
            agregadas += 1
        except Exception:
            errores += 1

    limpiar_stock_cuentas_activas()

    # Mensaje de respuesta limpio sin errores de sintaxis
    mensaje_final = (
        f"✅ **¡Proceso finalizado!**\n\n"
        f"📺 **Servicio:** {servicio}\n"
        f"📦 Cuentas agregadas correctamente: **{agregadas}**\n"
    )
    
    if errores > 0:
        mensaje_final += f"⚠️ Hubo errores en: {errores}\n"
        
    mensaje_final += "\nYa puedes verlas usando el botón de **Ver Stock Disponible**."

    await update.message.reply_text(mensaje_final, parse_mode="Markdown")

    datos_stock.clear()
    return ConversationHandler.END

# =========================
# GENERAR FACTURA
# =========================

def generar_factura():

    df = leer_datos()

    if df.empty:
        return "Fact_001"

    numeros = []

    for factura in df["Factura"]:

        try:
            numero = int(str(factura).replace("Fact_", ""))
            numeros.append(numero)

        except:
            pass

    if not numeros:
        return "Fact_001"

    nuevo = max(numeros) + 1

    return f"Fact_{str(nuevo).zfill(3)}"


# =========================
# GUARDAR CSV
# =========================

def guardar_cliente(
    factura,
    nombre,
    fecha,
    dias,
    servicio,
    cuenta
):

    with open(
        CSV_FILE,
        mode="a",
        newline="",
        encoding="utf-8-sig"
    ) as file:

        writer = csv.writer(file)

        writer.writerow([
            factura,
            nombre,
            fecha,
            dias,
            servicio,
            cuenta
        ])

    limpiar_stock_cuentas_activas()
# =========================
# OBTENER CHAT ID
# =========================

async def id(update: Update, context: ContextTypes.DEFAULT_TYPE):

    await update.message.reply_text(
        str(update.effective_chat.id)
    )
# =========================
# START
# =========================

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):

    teclado = [

        [
            InlineKeyboardButton("➕ Agregar Cliente", callback_data="menu_agregar")
        ],

        [
            InlineKeyboardButton("✏️ Modificar Cliente", callback_data="menu_modificar")
        ],

        [
            InlineKeyboardButton("🗑 Eliminar Cliente", callback_data="menu_eliminar")
        ],

        [
            InlineKeyboardButton("🔍 Buscar Cliente", callback_data="menu_buscar")
        ],

        [
            InlineKeyboardButton("📦 Ver Stock Disponible", callback_data="menu_ver_stock")
        ],

        [
            InlineKeyboardButton("➕ Agregar al Stock", callback_data="menu_add_stock")
        ],

        [
            InlineKeyboardButton("📅 Ver Hoy", callback_data="ver_hoy")
        ],

        [
            InlineKeyboardButton("❌ Vencidas", callback_data="ver_vencidas")
        ],

        [
            InlineKeyboardButton("📊 Resumen", callback_data="resumen")
        ]

    ]

    await update.message.reply_text(

        "🤖 BOT RECORDATORIOS Y STOCK\n\n"

        "Selecciona una opción:",

        reply_markup=InlineKeyboardMarkup(teclado)

    )

# =========================
# TODO
# =========================

async def todo(update: Update, context: ContextTypes.DEFAULT_TYPE):

    df = leer_datos()

    if df.empty:
        await update.message.reply_text("No hay datos")
        return

    mensaje = ""

    for _, row in df.iterrows():

        texto = (
            f"{row['Factura']} | "
            f"{row['Cliente']} | "
            f"{row['Servicio']} | "
            f"{row['Alerta']}\n"
        )

        if len(mensaje) + len(texto) > 4000:
            await update.message.reply_text(mensaje)
            mensaje = ""

        mensaje += texto

    if mensaje:
        await update.message.reply_text(mensaje)

# =========================
# VER ACTIVOS
# =========================

async def ver(update: Update, context: ContextTypes.DEFAULT_TYPE):

    df = leer_datos()

    activos = df[df["Dias_Restantes"] >= 0]

    if activos.empty:
        await update.message.reply_text("No hay activos")
        return

    mensaje = ""

    for _, row in activos.iterrows():

        mensaje += (
            f"👤 {row['Cliente']}\n"
            f"📺 {row['Servicio']}\n"
            f"⏳ {row['Alerta']}\n\n"
        )

    await update.message.reply_text(mensaje)

# =========================
# VENCIDAS
# =========================

async def vencidas(update: Update, context: ContextTypes.DEFAULT_TYPE):

    df = leer_datos()

    vencidas = df[df["Dias_Restantes"] < 0]

    if vencidas.empty:
        await update.message.reply_text("✅ No hay vencidas")
        return

    mensaje = ""

    for _, row in vencidas.iterrows():

        mensaje += (
            f"❌ {row['Cliente']}\n"
            f"📺 {row['Servicio']}\n"
            f"⛔ {row['Alerta']}\n\n"
        )

    await update.message.reply_text(mensaje)

# =========================
# BUSCAR
# =========================

async def buscar(update: Update, context: ContextTypes.DEFAULT_TYPE):

    if not context.args:
        await update.message.reply_text(
            "Usa: /buscar nombre"
        )
        return

    texto = " ".join(context.args).lower()

    df = leer_datos()

    resultados = df[
        df["Cliente"]
        .astype(str)
        .str.lower()
        .str.contains(texto)
    ]

    if resultados.empty:
        await update.message.reply_text(
            "❌ No encontrado"
        )
        return

    for _, row in resultados.iterrows():

        cuenta_mostrada = formatear_cuenta_compartida(row["Cuenta"], df)
        mensaje = (
            f"🧾 {row['Factura']}\n"
            f"👤 {row['Cliente']}\n"
            f"📺 {row['Servicio']}\n"
            f"📅 {row['Fecha_Vencimiento'].date()}\n"
            f"⏳ {row['Alerta']}\n"
            f"🔑 {cuenta_mostrada}\n"
        )

        await update.message.reply_text(mensaje)

# =========================
# TIPO
# =========================

async def tipo(update: Update, context: ContextTypes.DEFAULT_TYPE):

    if not context.args:
        await update.message.reply_text(
            "Usa: /tipo spotify"
        )
        return

    servicio = " ".join(context.args).lower()

    df = leer_datos()

    resultados = df[
        df["Servicio"]
        .astype(str)
        .str.lower()
        .str.contains(servicio)
    ]

    if resultados.empty:
        await update.message.reply_text(
            "❌ No encontrado"
        )
        return

    for _, row in resultados.iterrows():

        cuenta_mostrada = formatear_cuenta_compartida(row["Cuenta"], df)
        mensaje = (
            f"🧾 {row['Factura']}\n"
            f"👤 {row['Cliente']}\n"
            f"📺 {row['Servicio']}\n"
            f"📅 {row['Fecha_Vencimiento'].date()}\n"
            f"⏳ {row['Alerta']}\n"
            f"🔑 {cuenta_mostrada}\n"
        )

        await update.message.reply_text(mensaje)

# =========================
# CUENTAS
# =========================

async def cuentas(update: Update, context: ContextTypes.DEFAULT_TYPE):

    df = leer_datos()

    mensaje = ""

    for _, row in df.iterrows():

        mensaje += (
            f"{row['Servicio']} → "
            f"{row['Cuenta']}\n"
        )

    await update.message.reply_text(
        mensaje[:4000]
    )

# =========================
# AGREGAR
# =========================

async def agregar(update: Update, context: ContextTypes.DEFAULT_TYPE):

    try:

        texto = " ".join(context.args)

        partes = [
            x.strip()
            for x in texto.split("|")
        ]

        if len(partes) != 5:

            await update.message.reply_text(
                "Formato:\n"
                "/agregar nombre | fecha | dias | servicio | cuenta"
            )

            return

        nombre, fecha, dias, servicio, cuenta = partes

        factura = generar_factura()

        guardar_cliente(
            factura,
            nombre,
            fecha,
            dias,
            servicio,
            cuenta
        )

        await update.message.reply_text(
            f"✅ Cliente agregado\n\n"
            f"🧾 {factura}\n"
            f"👤 {nombre}"
        )
        await update.message.reply_text(
            formatear_mensaje_cliente(
                factura=factura,
                nombre=nombre,
                fecha=fecha,
                dias=dias,
                servicio=servicio,
                cuenta=cuenta
            )
        )

    except Exception as e:

        await update.message.reply_text(
            f"❌ Error: {e}"
        )


# =========================
# CONVERSACION AGREGAR CLIENTE
# =========================


async def recibir_nombre(update: Update, context: ContextTypes.DEFAULT_TYPE):

    datos_cliente["nombre"] = update.message.text

    await update.message.reply_text(
        "📺 Escribe el servicio:\n\n"
        "Ejemplo:\n"
        "Netflix"
    )

    return SERVICIO



async def recibir_servicio(update: Update, context: ContextTypes.DEFAULT_TYPE):

    datos_cliente["servicio"] = update.message.text

    await update.message.reply_text(
        "🔑 Escribe la cuenta:\n\n"
        "Ejemplo:\n"
        "correo@gmail.com"
    )

    return CUENTA



async def recibir_cuenta(update: Update, context: ContextTypes.DEFAULT_TYPE):

    datos_cliente["cuenta"] = update.message.text


    await update.message.reply_text(
        "⏳ ¿Cuántos días tendrá la cuenta?\n\n"
        "Ejemplo:\n"
        "30"
    )

    return DIAS



async def recibir_dias(update: Update, context: ContextTypes.DEFAULT_TYPE):

    try:

        dias = int(update.message.text)

        datos_cliente["dias"] = dias


        teclado = [
            [
                InlineKeyboardButton(
                    "📅 Hoy",
                    callback_data="fecha_hoy"
                )
            ]
        ]


        await update.message.reply_text(

            "📅 Escribe la fecha de inicio\n\n"
            "Formato:\n"
            "2026-07-16\n\n"
            "o presiona Hoy",

            reply_markup=InlineKeyboardMarkup(teclado)

        )

        return FECHA


    except:

        await update.message.reply_text(
            "❌ Escribe solamente números\nEjemplo: 30"
        )

        return DIAS




async def recibir_fecha(update: Update, context: ContextTypes.DEFAULT_TYPE):

    datos_cliente["fecha"] = update.message.text


    factura = generar_factura()


    datos_cliente["factura"] = factura


    mensaje = (

        "📋 CONFIRMAR CLIENTE\n\n"

        f"🧾 Factura: {factura}\n"
        f"👤 Cliente: {datos_cliente['nombre']}\n"
        f"📺 Servicio: {datos_cliente['servicio']}\n"
        f"🔑 Cuenta: {datos_cliente['cuenta']}\n"
        f"⏳ Días: {datos_cliente['dias']}\n"
        f"📅 Fecha: {datos_cliente['fecha']}\n"

    )


    teclado = [

        [
            InlineKeyboardButton(
                "✅ Guardar",
                callback_data="guardar_cliente"
            ),

            InlineKeyboardButton(
                "❌ Cancelar",
                callback_data="cancelar_cliente"
            )
        ]

    ]


    await update.message.reply_text(

        mensaje,

        reply_markup=InlineKeyboardMarkup(teclado)

    )


    return CONFIRMAR





async def boton_fecha(update: Update, context: ContextTypes.DEFAULT_TYPE):

    query = update.callback_query

    await query.answer()


    if query.data == "fecha_hoy":

        datos_cliente["fecha"] = datetime.now().strftime(
            "%Y-%m-%d"
        )


        factura = generar_factura()

        datos_cliente["factura"] = factura


        mensaje = (

            "📋 CONFIRMAR CLIENTE\n\n"

            f"🧾 Factura: {factura}\n"
            f"👤 Cliente: {datos_cliente['nombre']}\n"
            f"📺 Servicio: {datos_cliente['servicio']}\n"
            f"🔑 Cuenta: {datos_cliente['cuenta']}\n"
            f"⏳ Días: {datos_cliente['dias']}\n"
            f"📅 Fecha: {datos_cliente['fecha']}\n"

        )


        teclado = [
            [
                InlineKeyboardButton(
                    "✅ Guardar",
                    callback_data="guardar_cliente"
                ),

                InlineKeyboardButton(
                    "❌ Cancelar",
                    callback_data="cancelar_cliente"
                )
            ]
        ]


        await query.message.reply_text(

            mensaje,

            reply_markup=InlineKeyboardMarkup(teclado)

        )

        return CONFIRMAR




async def confirmar_cliente(update: Update, context: ContextTypes.DEFAULT_TYPE):

    query = update.callback_query

    await query.answer()


    if query.data == "guardar_cliente":


        guardar_cliente(

            datos_cliente["factura"],

            datos_cliente["nombre"],

            datos_cliente["fecha"],

            datos_cliente["dias"],

            datos_cliente["servicio"],

            datos_cliente["cuenta"]

        )


        await query.message.reply_text(

            "✅ Cliente guardado correctamente\n\n"

            f"🧾 {datos_cliente['factura']}"

        )
        await query.message.reply_text(
            formatear_mensaje_cliente(
                factura=datos_cliente["factura"],
                nombre=datos_cliente["nombre"],
                fecha=datos_cliente["fecha"],
                dias=datos_cliente["dias"],
                servicio=datos_cliente["servicio"],
                cuenta=datos_cliente["cuenta"]
            )
        )


        datos_cliente.clear()


        return ConversationHandler.END



    if query.data == "cancelar_cliente":


        datos_cliente.clear()


        await query.message.reply_text(

            "❌ Registro cancelado"

        )


        return ConversationHandler.END


# =========================
# ELIMINAR (CLIENTE O STOCK)
# =========================

async def eliminar(update: Update, context: ContextTypes.DEFAULT_TYPE):

    if not context.args:
        await update.message.reply_text(
            "Usa:\n"
            "/eliminar Fact_001 (para clientes)\n"
            "/eliminar STK_001 (para stock)"
        )
        return

    codigo = " ".join(context.args).strip()

    # Si es del stock (empieza con STK)
    if codigo.upper().startswith("STK"):
        df_stock = leer_stock()
        if df_stock.empty:
            await update.message.reply_text("❌ El archivo de stock está vacío.")
            return

        nuevo_df_stock = df_stock[df_stock["ID_Stock"].astype(str).str.strip().str.upper() != codigo.upper()]

        if len(df_stock) == len(nuevo_df_stock):
            await update.message.reply_text(f"❌ ID de stock no encontrado: {codigo}")
            return

        nuevo_df_stock.to_csv(STOCK_CSV, index=False, encoding="utf-8-sig")
        await update.message.reply_text(f"🗑 Stock eliminado con éxito: {codigo}")
        return

    # Si es un cliente normal (Factura)
    df = leer_datos()
    if df.empty:
        await update.message.reply_text(f"❌ Factura no encontrada: {codigo}")
        return

    nuevo_df = df[df["Factura"].astype(str).str.strip().str.upper() != codigo.upper()]

    if len(df) == len(nuevo_df):
        await update.message.reply_text(f"❌ Factura no encontrada: {codigo}")
        return

    nuevo_df = nuevo_df[[
        "Factura",
        "Cliente",
        "Fecha_Emision",
        "Dias",
        "Servicio",
        "Cuenta"
    ]]

    nuevo_df.to_csv(
        CSV_FILE,
        index=False,
        encoding="utf-8-sig"
    )

    await update.message.reply_text(
        f"🗑 Cliente eliminado: {codigo}"
    )

# =========================
# MODIFICAR
# =========================

async def modificar(update: Update, context: ContextTypes.DEFAULT_TYPE):

    try:

        texto = " ".join(context.args)

        partes = [
            x.strip()
            for x in texto.split("|")
        ]

        if len(partes) != 6:

            await update.message.reply_text(
                "Formato:\n"
                "/modificar Fact_001 | nombre | fecha | dias | servicio | cuenta"
            )

            return

        factura, nombre, fecha, dias, servicio, cuenta = partes

        df = leer_datos()

        # Buscar factura
        indice = df[
            df["Factura"] == factura
        ].index

        if len(indice) == 0:

            await update.message.reply_text(
                "❌ Factura no encontrada"
            )

            return

        i = indice[0]

        # Modificar datos
        df.at[i, "Cliente"] = nombre
        df.at[i, "Fecha_Emision"] = fecha
        df.at[i, "Dias"] = dias
        df.at[i, "Servicio"] = servicio
        df.at[i, "Cuenta"] = cuenta

        # Guardar
        df = df[[
            "Factura",
            "Cliente",
            "Fecha_Emision",
            "Dias",
            "Servicio",
            "Cuenta"
        ]]

        df.to_csv(
            CSV_FILE,
            index=False,
            encoding="utf-8-sig"
        )

        limpiar_stock_cuentas_activas()

        await update.message.reply_text(
            f"✅ Factura modificada\n\n"
            f"🧾 {factura}"
        )

    except Exception as e:

        await update.message.reply_text(
            f"❌ Error: {e}"
        )
        
        
# =========================
# INICIAR MODIFICAR
# =========================

async def iniciar_modificar(update: Update, context: ContextTypes.DEFAULT_TYPE):

    query = update.callback_query

    await query.answer()

    await query.message.reply_text(
        "🔎 Escribe el nombre del cliente:"
    )

    return MOD_NOMBRE        
###################
#########MODIFICAR CLIENTE
#=========================
async def recibir_nombre_modificar(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    nombre = update.message.text.strip().lower()

    df = leer_datos()

    resultados = df[
        df["Cliente"]
        .astype(str)
        .str.lower()
        .str.contains(nombre, na=False)
    ]

    if resultados.empty:

        await update.message.reply_text(
            "❌ No encontré clientes."
        )

        return ConversationHandler.END

    teclado = []

    mensaje = "👥 CLIENTES ENCONTRADOS\n\n"

    for indice, fila in resultados.iterrows():

        mensaje += (
            f"🧾 {fila['Factura']}\n"
            f"👤 {fila['Cliente']}\n"
            f"📺 {fila['Servicio']}\n"
            f"📅 Inicio: {fila['Fecha_Emision'].date()}\n\n"
        )

        teclado.append([
            InlineKeyboardButton(
                f"{fila['Factura']} | {fila['Servicio']}",
                callback_data=f"modificar_indice_{indice}"
            )
        ])

    await update.message.reply_text(
        mensaje,
        reply_markup=InlineKeyboardMarkup(teclado)
    )

    return MOD_FACTURA

async def seleccionar_factura_modificar(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    query = update.callback_query
    await query.answer()

    try:

        indice = int(
            query.data.replace(
                "modificar_indice_",
                ""
            )
        )

    except ValueError:

        await query.message.reply_text(
            "❌ No fue posible seleccionar el cliente."
        )

        return ConversationHandler.END

    df = leer_datos()

    if indice not in df.index:

        await query.message.reply_text(
            "❌ El cliente seleccionado ya no existe."
        )

        return ConversationHandler.END

    fila = df.loc[indice]

    datos_cliente["indice_modificar"] = indice
    datos_cliente["factura_modificar"] = str(fila["Factura"])

    mensaje = (

        "📋 CLIENTE SELECCIONADO\n\n"

        f"🧾 {fila['Factura']}\n"
        f"👤 {fila['Cliente']}\n"
        f"📺 {fila['Servicio']}\n"
        f"🔑 {fila['Cuenta']}\n"
        f"📅 Inicio: {fila['Fecha_Emision'].date()}\n"
        f"⏳ {fila['Dias']} días\n\n"

        "¿Qué deseas modificar?"
    )

    teclado = [

        [
            InlineKeyboardButton(
                "⏳ Renovar días",
                callback_data="accion_dias"
            )
        ],

        [
            InlineKeyboardButton(
                "🔑 Cambiar cuenta",
                callback_data="accion_cuenta"
            )
        ],

        [
            InlineKeyboardButton(
                "📅 Cambiar fecha",
                callback_data="accion_fecha"
            )
        ],

        [
            InlineKeyboardButton(
                "📺 Cambiar servicio",
                callback_data="accion_servicio"
            )
        ],

        [
            InlineKeyboardButton(
                "👤 Cambiar nombre",
                callback_data="accion_cliente"
            )
        ],

        [
            InlineKeyboardButton(
                "❌ Cancelar",
                callback_data="accion_cancelar"
            )
        ]

    ]

    await query.message.reply_text(
        mensaje,
        reply_markup=InlineKeyboardMarkup(teclado)
    )

    return MOD_ACCION

# ==========================================
# SELECCIONAR QUÉ DATO SE VA A MODIFICAR
# ==========================================

async def seleccionar_accion_modificar(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    query = update.callback_query
    await query.answer()

    accion = query.data

    if accion == "accion_dias":

        await query.message.reply_text(
            "⏳ Escribe la nueva cantidad de días:\n\n"
            "Ejemplo: 30"
        )

        return MOD_DIAS

    elif accion == "accion_cuenta":

        await query.message.reply_text(
            "🔑 Escribe la nueva cuenta:"
        )

        return MOD_CUENTA

    elif accion == "accion_fecha":

        await query.message.reply_text(
            "📅 Escribe la nueva fecha de inicio:\n\n"
            "Formato: 2026-07-29"
        )

        return MOD_FECHA

    elif accion == "accion_servicio":

        await query.message.reply_text(
            "📺 Escribe el nuevo servicio:"
        )

        return MOD_SERVICIO

    elif accion == "accion_cliente":

        await query.message.reply_text(
            "👤 Escribe el nuevo nombre del cliente:"
        )

        return MOD_CLIENTE

    elif accion == "accion_cancelar":

        datos_cliente.clear()

        await query.message.reply_text(
            "❌ Modificación cancelada."
        )

        return ConversationHandler.END


# ==========================================
# GUARDAR UNA MODIFICACIÓN EN EL CSV
# ==========================================

async def guardar_modificacion(
    update: Update,
    columna: str,
    valor
):

    indice = datos_cliente.get("indice_modificar")
    factura = datos_cliente.get("factura_modificar")

    if indice is None:

        await update.message.reply_text(
            "❌ No hay un cliente seleccionado.\n"
            "Inicia nuevamente con /start."
        )

        return ConversationHandler.END

    df = leer_datos()

    if indice not in df.index:

        await update.message.reply_text(
            "❌ El cliente seleccionado ya no existe."
        )

        datos_cliente.clear()

        return ConversationHandler.END

    # Modificar exactamente la fila seleccionada
    df.at[indice, columna] = valor

    df_guardar = df[[
        "Factura",
        "Cliente",
        "Fecha_Emision",
        "Dias",
        "Servicio",
        "Cuenta"
    ]].copy()

    df_guardar["Fecha_Emision"] = pd.to_datetime(
        df_guardar["Fecha_Emision"],
        errors="coerce"
    ).dt.strftime("%Y-%m-%d")

    df_guardar.to_csv(
        CSV_FILE,
        index=False,
        encoding="utf-8-sig"
    )

    limpiar_stock_cuentas_activas()

    await update.message.reply_text(
        "✅ Cliente modificado correctamente\n\n"
        f"🧾 Factura: {factura}\n"
        f"✏️ Campo modificado: {columna}\n"
        f"🆕 Nuevo valor: {valor}"
    )

    datos_cliente.clear()

    return ConversationHandler.END


# ==========================================
# RECIBIR NUEVOS DÍAS
# ==========================================
async def recibir_dias_modificar(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    try:

        nuevos_dias = int(update.message.text.strip())

        if nuevos_dias <= 0:
            raise ValueError

    except ValueError:

        await update.message.reply_text(
            "❌ Escribe una cantidad válida de días.\n\n"
            "Ejemplo: 30"
        )

        return MOD_DIAS

    indice = datos_cliente.get("indice_modificar")
    factura = datos_cliente.get("factura_modificar")

    if indice is None:

        await update.message.reply_text(
            "❌ No hay un cliente seleccionado.\n"
            "Inicia nuevamente con /start."
        )

        return ConversationHandler.END

    df = leer_datos()

    if indice not in df.index:

        await update.message.reply_text(
            "❌ El cliente seleccionado ya no existe."
        )

        datos_cliente.clear()

        return ConversationHandler.END

    # Fecha actual de México
    fecha_hoy = datetime.now(
        ZoneInfo("America/Mexico_City")
    ).strftime("%Y-%m-%d")

    # Renovar días y reiniciar la fecha desde hoy
    df.at[indice, "Dias"] = nuevos_dias
    df.at[indice, "Fecha_Emision"] = fecha_hoy

    df_guardar = df[[
        "Factura",
        "Cliente",
        "Fecha_Emision",
        "Dias",
        "Servicio",
        "Cuenta"
    ]].copy()

    df_guardar["Fecha_Emision"] = pd.to_datetime(
        df_guardar["Fecha_Emision"],
        errors="coerce"
    ).dt.strftime("%Y-%m-%d")

    df_guardar.to_csv(
        CSV_FILE,
        index=False,
        encoding="utf-8-sig"
    )

    limpiar_stock_cuentas_activas()

    fecha_vencimiento = (
        pd.Timestamp(fecha_hoy) +
        pd.Timedelta(days=nuevos_dias)
    ).strftime("%Y-%m-%d")

    await update.message.reply_text(
        "✅ Cliente renovado correctamente\n\n"
        f"🧾 Factura: {factura}\n"
        f"📅 Nuevo inicio: {fecha_hoy}\n"
        f"⏳ Nuevos días: {nuevos_dias}\n"
        f"📆 Nuevo vencimiento: {fecha_vencimiento}"
    )

    datos_cliente.clear()

    return ConversationHandler.END

# ==========================================
# RECIBIR NUEVA CUENTA
# ==========================================

async def recibir_cuenta_modificar(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    nueva_cuenta = update.message.text.strip()

    if not nueva_cuenta:

        await update.message.reply_text(
            "❌ La cuenta no puede estar vacía."
        )

        return MOD_CUENTA

    return await guardar_modificacion(
        update,
        "Cuenta",
        nueva_cuenta
    )


# ==========================================
# RECIBIR NUEVA FECHA
# ==========================================

async def recibir_fecha_modificar(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    texto_fecha = update.message.text.strip()

    try:

        nueva_fecha = datetime.strptime(
            texto_fecha,
            "%Y-%m-%d"
        ).strftime("%Y-%m-%d")

    except ValueError:

        await update.message.reply_text(
            "❌ Fecha inválida.\n\n"
            "Usa este formato:\n"
            "2026-07-29"
        )

        return MOD_FECHA

    return await guardar_modificacion(
        update,
        "Fecha_Emision",
        nueva_fecha
    )


# ==========================================
# RECIBIR NUEVO SERVICIO
# ==========================================

async def recibir_servicio_modificar(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    nuevo_servicio = update.message.text.strip()

    if not nuevo_servicio:

        await update.message.reply_text(
            "❌ El servicio no puede estar vacío."
        )

        return MOD_SERVICIO

    return await guardar_modificacion(
        update,
        "Servicio",
        nuevo_servicio
    )


# ==========================================
# RECIBIR NUEVO NOMBRE
# ==========================================

async def recibir_cliente_modificar(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    nuevo_nombre = update.message.text.strip()

    if not nuevo_nombre:

        await update.message.reply_text(
            "❌ El nombre no puede estar vacío."
        )

        return MOD_CLIENTE

    return await guardar_modificacion(
        update,
        "Cliente",
        nuevo_nombre
    )
# =========================
async def probar(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await revisar_vencimientos(context)
    
async def revisar_vencimientos(context: ContextTypes.DEFAULT_TYPE):

    df = leer_datos()

    hoy = df[df["Dias_Restantes"] == 0]
    vencidas = df[df["Dias_Restantes"] < 0]

    mensaje = (
        "🚨 RECORDATORIO DE FACTURAS\n\n"
        f"📅 Hoy vencen: {len(hoy)}\n"
        f"❌ Vencidas: {len(vencidas)}"
    )

    teclado = [
        [InlineKeyboardButton("📅 Ver hoy", callback_data="ver_hoy")],
        [InlineKeyboardButton("❌ Ver vencidas", callback_data="ver_vencidas")],
        [InlineKeyboardButton("📊 Resumen", callback_data="resumen")]
    ]

    await context.bot.send_message(
        chat_id=CHAT_ID,
        text=mensaje,
        reply_markup=InlineKeyboardMarkup(teclado)
    )

async def botones(update: Update, context: ContextTypes.DEFAULT_TYPE):

    query = update.callback_query
    await query.answer()

    opcion = query.data

    if opcion == "menu_agregar":

        await query.message.reply_text(
            "👤 Escribe el nombre del cliente:"
        )

        return NOMBRE

    if opcion == "menu_eliminar":

        await query.message.reply_text(
            "🗑 Para eliminar utiliza:\n\n"
            "/eliminar Fact_001"
        )

        return

    if opcion == "menu_buscar":

        await query.message.reply_text(
            "🔍 Para buscar utiliza:\n\n"
            "/buscar nombre"
        )

        return

    if opcion == "menu_ver_stock":
        limpiar_stock_cuentas_activas()
        df = leer_stock()
        if df.empty:
            await query.edit_message_text("📦 El stock está completamente vacío.")
            return

        disponibles = df[df["Estado"] == "Disponible"]
        if disponibles.empty:
            await query.edit_message_text("❌ No hay cuentas disponibles para vender.")
            return

        # Agrupar servicios sin importar mayúsculas o minúsculas
        servicios_norm = disponibles["Servicio"].dropna().astype(str).str.strip()
        claves_unicas = []
        etiquetas_servicio = {}
        for serv in servicios_norm:
            clave = serv.lower()
            if clave not in etiquetas_servicio:
                claves_unicas.append(clave)
                etiquetas_servicio[clave] = serv

        teclado = []
        for clave in claves_unicas:
            cantidad = int((servicios_norm.str.lower() == clave).sum())
            etiqueta = etiquetas_servicio[clave]
            teclado.append([
                InlineKeyboardButton(
                    f"📺 {etiqueta} ({cantidad} disponibles)",
                    callback_data=f"stock_serv_{clave}"
                )
            ])

        await query.edit_message_text(
            "📦 **SELECCIONA EL SERVICIO**\n\n"
            "Elige qué tipo de cuenta deseas consultar:",
            reply_markup=InlineKeyboardMarkup(teclado),
            parse_mode="Markdown"
        )
        return

    # Manejar la selección del servicio específico (insensible a mayúsculas/minúsculas)
    if opcion.startswith("stock_serv_"):
        servicio_elegido = opcion.replace("stock_serv_", "").strip()
        
        df = leer_stock()
        disponibles = df[
            (df["Estado"] == "Disponible")
            & (df["Servicio"].astype(str).str.strip().str.lower() == servicio_elegido.lower())
        ]

        if disponibles.empty:
            await query.edit_message_text(f"❌ No hay cuentas disponibles para {servicio_elegido}.")
            return

        titulo_servicio = str(disponibles["Servicio"].iloc[0]).strip().upper()
        await query.edit_message_text(f"📦 STOCK DE: {titulo_servicio} 📦")

        for _, row in disponibles.iterrows():
            id_stk = str(row["ID_Stock"]).strip()
            texto_item = (
                f"🆔 {id_stk}\n"
                f"🔑 Cuenta/Clave: {row['Cuenta']}\n"
                f"📅 Ingreso: {row['Fecha_Ingreso']}"
            )
            boton_vender = InlineKeyboardMarkup([
                [InlineKeyboardButton("🛒 Vender esta cuenta", callback_data=f"vender_stk_{id_stk}")]
            ])
            await query.message.reply_text(texto_item, reply_markup=boton_vender)

        return

    if opcion == "menu_add_stock":
        await query.message.reply_text(
            "📺 Escribe el nombre del servicio para las cuentas:"
        )
        return STOCK_SERVICIO

    df = leer_datos()

    # =====================
    # VER HOY
    # =====================

    if opcion == "ver_hoy":

        hoy = df[df["Dias_Restantes"] == 0]

        if hoy.empty:

            await query.edit_message_text(
                "✅ Hoy no vence ninguna factura."
            )

            return

        mensaje = "📅 FACTURAS QUE VENCEN HOY\n\n"

        for _, row in hoy.iterrows():

            mensaje += (
                f"🧾 {row['Factura']}\n"
                f"👤 {row['Cliente']}\n"
                f"📺 {row['Servicio']}\n\n"
            )

        await query.edit_message_text(mensaje)

        return

    # =====================
    # VENCIDAS
    # =====================

    if opcion == "ver_vencidas":

        vencidas = df[df["Dias_Restantes"] < 0]

        if vencidas.empty:

            await query.edit_message_text(
                "✅ No hay facturas vencidas."
            )

            return

        mensaje = (
            f"❌ FACTURAS VENCIDAS ({len(vencidas)})\n\n"
        )

        for _, row in vencidas.iterrows():

            mensaje += (
                f"🧾 {row['Factura']}\n"
                f"👤 {row['Cliente']}\n"
                f"📺 {row['Servicio']}\n"
                f"{row['Alerta']}\n\n"
            )

        await query.edit_message_text(mensaje)

        return

    # =====================
    # RESUMEN
    # =====================

    if opcion == "resumen":

        activos = len(df[df["Dias_Restantes"] >= 0])

        vencidas = len(df[df["Dias_Restantes"] < 0])

        hoy = len(df[df["Dias_Restantes"] == 0])

        proximas = len(
            df[
                (df["Dias_Restantes"] > 0)
                &
                (df["Dias_Restantes"] <= 3)
            ]
        )

        mensaje = (
            "📊 RESUMEN GENERAL\n\n"
            f"👥 Clientes: {len(df)}\n\n"
            f"📅 Vencen hoy: {hoy}\n"
            f"⚠️ Próximas (3 días): {proximas}\n"
            f"❌ Vencidas: {vencidas}\n"
            f"✅ Activas: {activos}"
        )

        await query.edit_message_text(mensaje)
        
# BOT
# =========================

app = (
    ApplicationBuilder()
    .token(TOKEN)
    .build()
)

class _ChatAutorizadoFilter(filters.MessageFilter):
    def filter(self, message):
        return bool(message.chat and int(message.chat.id) == int(CHAT_ID))

class _CallbackAutorizadoFilter(filters.UpdateFilter):
    def filter(self, update):
        chat = update.effective_chat
        return bool(chat and int(chat.id) == int(CHAT_ID))

_chat_auth_filter = _ChatAutorizadoFilter()
_cb_auth_filter = _CallbackAutorizadoFilter()

job_queue = app.job_queue

job_queue.run_daily(
    revisar_vencimientos,
    time=time(
        hour=12,
        minute=3,
        tzinfo=ZoneInfo("America/Mexico_City")
    )
)

conv_agregar = ConversationHandler(

    entry_points=[
        CallbackQueryHandler(
            botones,
            pattern="^menu_agregar$"
        )
    ],


    states={

        NOMBRE:[
            MessageHandler(
                _chat_auth_filter & filters.TEXT & ~filters.COMMAND,
                recibir_nombre
            )
        ],


        SERVICIO:[
            MessageHandler(
                _chat_auth_filter & filters.TEXT & ~filters.COMMAND,
                recibir_servicio
            )
        ],


        CUENTA:[
            MessageHandler(
                _chat_auth_filter & filters.TEXT & ~filters.COMMAND,
                recibir_cuenta
            )
        ],


        DIAS:[
            MessageHandler(
                _chat_auth_filter & filters.TEXT & ~filters.COMMAND,
                recibir_dias
            )
        ],


        FECHA:[
            MessageHandler(
                _chat_auth_filter & filters.TEXT & ~filters.COMMAND,
                recibir_fecha
            ),

            CallbackQueryHandler(
                boton_fecha,
                pattern="^fecha_hoy$"
            )
        ],


        CONFIRMAR:[
            CallbackQueryHandler(
                confirmar_cliente,
                pattern="^(guardar_cliente|cancelar_cliente)$"
            )
        ]

    },


    fallbacks=[]

)

conv_modificar = ConversationHandler(

    entry_points=[

        CallbackQueryHandler(
            iniciar_modificar,
            pattern="^menu_modificar$"
        )

    ],

    states={

        MOD_NOMBRE: [

            MessageHandler(
                _chat_auth_filter & filters.TEXT & ~filters.COMMAND,
                recibir_nombre_modificar
            )

        ],

        MOD_FACTURA: [

            CallbackQueryHandler(
                seleccionar_factura_modificar,
                pattern="^modificar_indice_"
            )

        ],

        MOD_ACCION: [

            CallbackQueryHandler(
                seleccionar_accion_modificar,
                pattern="^accion_"
            )

        ],

        MOD_DIAS: [

            MessageHandler(
                _chat_auth_filter & filters.TEXT & ~filters.COMMAND,
                recibir_dias_modificar
            )

        ],

        MOD_CUENTA: [

            MessageHandler(
                _chat_auth_filter & filters.TEXT & ~filters.COMMAND,
                recibir_cuenta_modificar
            )

        ],

        MOD_FECHA: [

            MessageHandler(
                _chat_auth_filter & filters.TEXT & ~filters.COMMAND,
                recibir_fecha_modificar
            )

        ],

        MOD_SERVICIO: [

            MessageHandler(
                _chat_auth_filter & filters.TEXT & ~filters.COMMAND,
                recibir_servicio_modificar
            )

        ],

        MOD_CLIENTE: [

            MessageHandler(
                _chat_auth_filter & filters.TEXT & ~filters.COMMAND,
                recibir_cliente_modificar
            )

        ]

    },

    fallbacks=[],

    allow_reentry=True
)

conv_stock = ConversationHandler(
    entry_points=[
        CallbackQueryHandler(
            iniciar_agregar_stock,
            pattern="^menu_add_stock$"
        )
    ],
    states={
        STOCK_SERVICIO: [
            MessageHandler(
                _chat_auth_filter & filters.TEXT & ~filters.COMMAND,
                recibir_servicio_stock
            )
        ],
        STOCK_CUENTAS: [
            MessageHandler(
                _chat_auth_filter & filters.TEXT & ~filters.COMMAND,
                recibir_cuentas_stock
            )
        ]
    },
    fallbacks=[]
)

conv_venta_stock = ConversationHandler(
    entry_points=[
        CallbackQueryHandler(
            iniciar_venta_stock_clic,
            pattern="^vender_stk_"
        )
    ],
    states={
        VENTA_STOCK_CLIENTE: [
            MessageHandler(
                _chat_auth_filter & filters.TEXT & ~filters.COMMAND,
                recibir_cliente_venta_stock
            )
        ],
        VENTA_STOCK_DIAS: [
            MessageHandler(
                _chat_auth_filter & filters.TEXT & ~filters.COMMAND,
                recibir_dias_venta_stock_texto
            ),
            CallbackQueryHandler(
                recibir_dias_venta_stock_boton,
                pattern="^vsdias_"
            )
        ]
    },
    fallbacks=[]
)

app.add_handler(CommandHandler("start", start, filters=_chat_auth_filter))
app.add_handler(CommandHandler("stock", ver_stock, filters=_chat_auth_filter))
app.add_handler(CommandHandler("addstock", add_stock, filters=_chat_auth_filter))
app.add_handler(CommandHandler("vender", vender_stock, filters=_chat_auth_filter))
app.add_handler(CommandHandler("todo", todo, filters=_chat_auth_filter))
app.add_handler(CommandHandler("ver", ver, filters=_chat_auth_filter))
app.add_handler(CommandHandler("vencidas", vencidas, filters=_chat_auth_filter))
app.add_handler(CommandHandler("buscar", buscar, filters=_chat_auth_filter))
app.add_handler(CommandHandler("tipo", tipo, filters=_chat_auth_filter))
app.add_handler(CommandHandler("cuentas", cuentas, filters=_chat_auth_filter))
app.add_handler(CommandHandler("agregar", agregar, filters=_chat_auth_filter))
app.add_handler(CommandHandler("eliminar", eliminar, filters=_chat_auth_filter))
app.add_handler(CommandHandler("modificar", modificar, filters=_chat_auth_filter))
app.add_handler(CommandHandler("id", id, filters=_chat_auth_filter))

app.add_handler(conv_agregar)
app.add_handler(conv_modificar)
app.add_handler(conv_stock)
app.add_handler(conv_venta_stock)

app.add_handler(
    CallbackQueryHandler(
        botones,
        block=False
    ),
    group=1
)

# Bloquear callbacks de chats distintos a CHAT_ID en grupo -1
async def _guard_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not es_chat_autorizado(update):
        await bloquear_no_autorizado(update, context)
        raise ApplicationHandlerStop()

from telegram.ext import ApplicationHandlerStop
app.add_handler(CallbackQueryHandler(_guard_callback), group=-1)

app.add_handler(CommandHandler("probar", probar, filters=_chat_auth_filter))

print("✅ Bot corriendo...")
app.run_polling()
