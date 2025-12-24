import ccxt
import time
from datetime import datetime
from threading import Thread
import requests

# ===== НАСТРОЙКИ MEXC API =====
MEXC_API_KEY = "mx0vglHAT4caJ92VDH"  # ← ВСТАВЬ СВОЙ API KEY
MEXC_SECRET_KEY = "9f556ed0c76a401ba163267dd8d1cf25"  # ← ВСТАВЬ СВОЙ SECRET KEY

# ===== НАСТРОЙКИ TELEGRAM =====
TELEGRAM_TOKEN = "8505291037:AAEXl-02fsAlrwo1XsJnV9upqcE27qZxjvY"
ADMIN_CHAT_ID = 572827859
SUBSCRIBERS = [572827859, 798865651, 657476750]

# ===== НАСТРОЙКИ ТОРГОВЛИ =====
# Формат для FUTURES: Symbol/USDT:USDT
SYMBOLS = ["ELX/USDT:USDT", "ARIAIP/USDT:USDT"]
VOLUME_THRESHOLD = 100000

monitoring_active = True
debug_mode = False
alerted_candles = {}

# ===== ИНИЦИАЛИЗАЦИЯ MEXC =====
def init_mexc():
    """Инициализация MEXC FUTURES"""
    try:
        exchange = ccxt.mexc({
            'apiKey': MEXC_API_KEY,
            'secret': MEXC_SECRET_KEY,
            'enableRateLimit': True,
            'options': {
                'defaultType': 'swap',  # ВАЖНО: swap = бессрочные фьючерсы
                'defaultMarginMode': 'cross',
            }
        })
        
        # Загружаем рынки
        markets = exchange.load_markets()
        
        print("✅ MEXC FUTURES подключен успешно")
        print(f"📊 Доступно futures рынков: {len([m for m in markets.values() if m.get('swap')])}")
        
        # Проверяем наши символы
        print("\n🔍 Проверка символов:")
        for symbol in SYMBOLS:
            if symbol in exchange.markets:
                market = exchange.markets[symbol]
                print(f"   ✅ {symbol}")
                print(f"      Тип: {market.get('type')} | Swap: {market.get('swap')}")
                print(f"      ID на бирже: {market.get('id')}")
            else:
                print(f"   ❌ {symbol} НЕ НАЙДЕН!")
                # Ищем похожие
                similar = [s for s in exchange.markets.keys() if symbol.split('/')[0] in s]
                if similar:
                    print(f"      Похожие: {similar[:3]}")
        
        return exchange
    except Exception as e:
        print(f"❌ Ошибка подключения к MEXC: {e}")
        import traceback
        traceback.print_exc()
        return None

# Создаем глобальный объект exchange
mexc = init_mexc()

# ===== ПОЛУЧЕНИЕ ДАННЫХ =====
def get_current_candle_volume(symbol):
    """
    Получение ОБЪЕМА ТЕКУЩЕЙ МИНУТНОЙ СВЕЧИ
    Возвращает данные ТОЛЬКО по фьючерсам
    """
    try:
        if not mexc:
            print(f"   ❌ MEXC не инициализирован")
            return None
        
        # Проверяем что это futures рынок
        if symbol not in mexc.markets:
            print(f"   ❌ Символ {symbol} не найден")
            return None
        
        market = mexc.markets[symbol]
        if not market.get('swap'):
            print(f"   ⚠️ {symbol} не является фьючерсным контрактом!")
            return None
        
        # Получаем последние 2 минутные свечи
        # [timestamp, open, high, low, close, volume]
        ohlcv = mexc.fetch_ohlcv(
            symbol=symbol,
            timeframe='1m',  # 1 минута
            limit=2
        )
        
        if not ohlcv or len(ohlcv) == 0:
            print(f"   ❌ Нет данных OHLCV для {symbol}")
            return None
        
        # Берем ПОСЛЕДНЮЮ свечу (может быть незакрытая)
        latest_candle = ohlcv[-1]
        
        timestamp = latest_candle[0] / 1000  # мс -> сек
        open_price = float(latest_candle[1])
        high_price = float(latest_candle[2])
        low_price = float(latest_candle[3])
        close_price = float(latest_candle[4])
        volume = float(latest_candle[5])  # Объем В КОНТРАКТАХ
        
        # Объем в USD = volume * цена контракта
        # Для MEXC перпетуалов обычно 1 контракт = 1 базовая валюта
        volume_usd = volume * close_price
        
        candle_time = datetime.fromtimestamp(timestamp).strftime('%H:%M')
        
        return {
            'timestamp': timestamp,
            'candle_time': candle_time,
            'open': open_price,
            'high': high_price,
            'low': low_price,
            'close': close_price,
            'volume_contracts': volume,
            'volume_usd': volume_usd
        }
        
    except ccxt.NetworkError as e:
        print(f"   ❌ Сетевая ошибка для {symbol}: {e}")
        return None
    except ccxt.ExchangeError as e:
        print(f"   ❌ Ошибка биржи для {symbol}: {e}")
        return None
    except Exception as e:
        print(f"   ❌ Неизвестная ошибка для {symbol}: {e}")
        import traceback
        traceback.print_exc()
        return None

# ===== TELEGRAM ФУНКЦИИ =====
def send_telegram(chat_id, message):
    """Отправка в Telegram"""
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    data = {"chat_id": chat_id, "text": message, "parse_mode": "HTML"}
    try:
        requests.post(url, data=data, timeout=10)
    except Exception as e:
        print(f"❌ Telegram error: {e}")

def send_to_all(message):
    """Отправка всем подписчикам"""
    for chat_id in SUBSCRIBERS:
        send_telegram(chat_id, f"@Sergeuwh\n{message}")

def get_updates(offset=None):
    """Получение обновлений"""
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/getUpdates"
    params = {"offset": offset, "timeout": 30}
    try:
        response = requests.get(url, params=params, timeout=35)
        return response.json()
    except:
        return None

# ===== МОНИТОРИНГ =====
def check_volumes():
    """Проверка объемов МИНУТНЫХ СВЕЧЕЙ"""
    alerts = []
    debug_info = []
    
    for symbol in SYMBOLS:
        candle = get_current_candle_volume(symbol)
        timestamp = datetime.now().strftime('%H:%M:%S')
        
        if candle:
            volume_usd = candle['volume_usd']
            
            debug_info.append(
                f"📊 <b>{symbol}</b> [FUTURES]\n"
                f"🕐 Свеча: {candle['candle_time']}\n"
                f"💰 Объем минутной свечи: <b>${volume_usd:,.0f}</b>\n"
                f"📊 Контрактов: {candle['volume_contracts']:,.0f}\n"
                f"💵 Цена: ${candle['close']:.8f}\n"
                f"📈 High: ${candle['high']:.8f}\n"
                f"📉 Low: ${candle['low']:.8f}"
            )
            
            print(f"[{timestamp}] {symbol} (FUTURES):")
            print(f"  Свеча: {candle['candle_time']}")
            print(f"  Объем свечи: ${volume_usd:,.0f} ({candle['volume_contracts']:,.0f} контрактов)")
            print(f"  Цена: ${candle['close']:.8f}")
            
            # Проверка на превышение порога
            candle_key = f"{symbol}_{int(candle['timestamp'])}"
            
            if volume_usd >= VOLUME_THRESHOLD and candle_key not in alerted_candles:
                alerted_candles[candle_key] = True
                
                price_change = ((candle['close'] - candle['open']) / candle['open'] * 100) if candle['open'] > 0 else 0
                
                alerts.append(
                    f"🔥 <b>{symbol}</b> [FUTURES]\n"
                    f"🕐 Свеча: {candle['candle_time']}\n"
                    f"💰 Объем свечи: <b>${volume_usd:,.0f}</b>\n"
                    f"📊 Контрактов: {candle['volume_contracts']:,.0f}\n"
                    f"💵 Цена: ${candle['close']:.8f}\n"
                    f"📈 High: ${candle['high']:.8f}\n"
                    f"📉 Low: ${candle['low']:.8f}\n"
                    f"📊 Изменение свечи: {price_change:+.2f}%\n"
                    f"⏰ {timestamp}"
                )
                
                # Очистка старых записей
                if len(alerted_candles) > 20:
                    alerted_candles.pop(list(alerted_candles.keys())[0])
        else:
            debug_info.append(f"❌ <b>{symbol}</b>: нет данных")
            print(f"[{timestamp}] {symbol}: Нет данных")
    
    return alerts, debug_info

# ===== КОМАНДЫ =====
def handle_command(chat_id, command, username):
    """Обработка команд"""
    global monitoring_active, debug_mode
    
    command = command.lower().strip()
    
    if command == "/start":
        send_telegram(chat_id, 
            "🤖 <b>Бот мониторинга MEXC FUTURES</b>\n\n"
            "<b>Команды:</b>\n"
            "/status - статус бота\n"
            "/debug on - включить отладку\n"
            "/debug off - выключить отладку\n"
            "/test - тестовая проверка свечи\n"
            "/subscribe - подписаться на алерты\n"
            "/unsubscribe - отписаться\n"
            "/list - список подписчиков (админ)\n"
            "/stop - остановить мониторинг (админ)"
        )
    
    elif command == "/status":
        status = "🟢 Активен" if monitoring_active else "🔴 Остановлен"
        debug_status = "🔍 Включен" if debug_mode else "⚫️ Выключен"
        api_status = "🔑 С ключами" if MEXC_API_KEY else "🌐 Публичный"
        mexc_status = "✅ Подключен" if mexc else "❌ Не подключен"
        
        send_telegram(chat_id,
            f"📊 <b>Статус бота</b>\n\n"
            f"MEXC FUTURES: {mexc_status}\n"
            f"Мониторинг: {status}\n"
            f"Отладка: {debug_status}\n"
            f"API: {api_status}\n"
            f"Монеты: {', '.join([s.split('/')[0] for s in SYMBOLS])}\n"
            f"Порог: ${VOLUME_THRESHOLD:,}\n"
            f"Подписчиков: {len(SUBSCRIBERS)}"
        )
    
    elif command == "/test":
        send_telegram(chat_id, "🔍 Проверка данных...")
        alerts, debug_info = check_volumes()
        if debug_info:
            msg = "🧪 <b>ТЕСТ - Текущие данные</b>\n━━━━━━━━━━━━━━━━━━\n\n" + "\n\n".join(debug_info)
            send_telegram(chat_id, msg)
        else:
            send_telegram(chat_id, "❌ Нет данных")
    
    elif command.startswith("/debug"):
        if "on" in command:
            debug_mode = True
            send_telegram(chat_id, "🔍 Режим отладки ВКЛЮЧЕН\nБудут приходить данные о МИНУТНЫХ СВЕЧАХ каждую минуту")
        elif "off" in command:
            debug_mode = False
            send_telegram(chat_id, "⚫️ Режим отладки ВЫКЛЮЧЕН")
        else:
            send_telegram(chat_id, "Используй: /debug on или /debug off")
    
    elif command == "/subscribe":
        if chat_id not in SUBSCRIBERS:
            SUBSCRIBERS.append(chat_id)
            send_telegram(chat_id, f"✅ Вы подписаны на алерты!\nВаш ID: {chat_id}")
        else:
            send_telegram(chat_id, "ℹ️ Вы уже подписаны")
    
    elif command == "/unsubscribe":
        if chat_id in SUBSCRIBERS and chat_id != ADMIN_CHAT_ID:
            SUBSCRIBERS.remove(chat_id)
            send_telegram(chat_id, "❌ Вы отписались от алертов")
        else:
            send_telegram(chat_id, "ℹ️ Админ не может отписаться")
    
    elif command == "/list":
        if chat_id == ADMIN_CHAT_ID:
            subs_list = "\n".join([f"• {sub}" for sub in SUBSCRIBERS])
            send_telegram(chat_id, f"👥 <b>Подписчики ({len(SUBSCRIBERS)}):</b>\n{subs_list}")
        else:
            send_telegram(chat_id, "❌ Доступно только админу")
    
    elif command == "/stop":
        if chat_id == ADMIN_CHAT_ID:
            monitoring_active = False
            send_telegram(chat_id, "🛑 Мониторинг остановлен")
        else:
            send_telegram(chat_id, "❌ Доступно только админу")
    
    else:
        send_telegram(chat_id, "❓ Неизвестная команда. Используй /start")

# ===== LISTENER =====
def telegram_listener():
    """Слушатель команд Telegram"""
    offset = None
    print("🎧 Telegram listener запущен")
    
    while monitoring_active:
        try:
            updates = get_updates(offset)
            if updates and updates.get('result'):
                for update in updates['result']:
                    offset = update['update_id'] + 1
                    
                    if 'message' in update:
                        message = update['message']
                        chat_id = message['chat']['id']
                        text = message.get('text', '')
                        username = message['from'].get('username', 'Unknown')
                        
                        if text.startswith('/'):
                            print(f"📨 Команда от {username} ({chat_id}): {text}")
                            handle_command(chat_id, text, username)
            
            time.sleep(1)
        except Exception as e:
            print(f"Listener error: {e}")
            time.sleep(5)

# ===== MAIN =====
def main():
    """Основной цикл мониторинга"""
    print("="*60)
    print("🚀 Запуск бота мониторинга MEXC FUTURES")
    print("="*60)
    
    if not mexc:
        print("❌ MEXC не инициализирован! Проверь интернет или API ключи")
        return
    
    # Запуск listener
    listener_thread = Thread(target=telegram_listener, daemon=True)
    listener_thread.start()
    
    # Уведомление о запуске
    send_to_all(
        "🤖 <b>БОТ ЗАПУЩЕН!</b> [MEXC FUTURES]\n\n"
        f"📊 Мониторинг: {', '.join([s.split('/')[0] for s in SYMBOLS])}\n"
        f"📈 Порог объема МИНУТНОЙ СВЕЧИ: ${VOLUME_THRESHOLD:,}\n"
        f"⏱ Интервал проверки: 60 сек\n\n"
        "Команды: /start"
    )
    
    check_count = 0
    
    while monitoring_active:
        try:
            check_count += 1
            print(f"\n{'='*50}")
            print(f"🔍 Проверка #{check_count} - {datetime.now().strftime('%H:%M:%S')}")
            print(f"{'='*50}")
            
            alerts, debug_info = check_volumes()
            
            # Отправка алертов
            if alerts:
                message = (
                    "⚠️ <b>ОБЪЕМ МИНУТНОЙ СВЕЧИ &gt; 100K!</b>\n"
                    "━━━━━━━━━━━━━━━━━━\n\n" + 
                    "\n━━━━━━━━━━━━━━━━━━\n".join(alerts)
                )
                send_to_all(message)
            
            # Режим отладки
            if debug_mode and debug_info:
                debug_message = (
                    "🔍 <b>DEBUG - Минутные свечи FUTURES</b>\n"
                    "━━━━━━━━━━━━━━━━━━\n\n" +
                    "\n\n".join(debug_info)
                )
                send_to_all(debug_message)
            
            print(f"\n⏳ Ожидание 60 секунд...")
            time.sleep(60)
            
        except KeyboardInterrupt:
            print("\n\n🛑 Остановка бота...")
            send_to_all("🛑 <b>Бот остановлен</b>")
            break
        except Exception as e:
            print(f"\n❌ Ошибка: {e}")
            import traceback
            traceback.print_exc()
            time.sleep(60)

if __name__ == "__main__":
    main()