//+------------------------------------------------------------------+
//|                                           TraderAI_EA.mq5        |
//|                     Primary MT5 connection layer via TCP socket  |
//|              FR-001: Bidirectional connection with Python backend |
//+------------------------------------------------------------------+
#property copyright "Trader AI System"
#property link      ""
#property version   "1.0.0"
#property description "Expert Advisor for Trader AI System"
#property description "Provides TCP socket communication with Python backend"
#property description "FR-001: Primary MT5 connection layer"

#include <Trade\Trade.mqh>
#include <Trade\PositionInfo.mqh>
#include <Trade\AccountInfo.mqh>
#include <Trade\SymbolInfo.mqh>
#include <Json.mqh>  // Uses standard MQL5 JSON library

//+------------------------------------------------------------------+
//| Input parameters                                                 |
//+------------------------------------------------------------------+
input int      SocketPort         = 15555;          // TCP Socket Port
input int      HeartbeatInterval  = 5;              // Heartbeat interval (s)
input int      MaxRetries         = 5;              // Max reconnection attempts
input int      RetryDelay         = 3;              // Delay between retries (s)
input string   TradingPassword    = "";             // Trading password (optional)
input bool     EnableTrading      = true;           // Allow trade execution
input bool     LogVerbose         = false;          // Verbose logging

//+------------------------------------------------------------------+
//| Global variables                                                 |
//+------------------------------------------------------------------+
CTrade         m_trade;
CPositionInfo  m_position;
CAccountInfo   m_account;
CSymbolInfo    m_symbol;

int            m_socket           = INVALID_HANDLE;
int            m_listener         = INVALID_HANDLE;
bool           m_connected        = false;
datetime       m_last_heartbeat   = 0;
int            m_retry_count      = 0;
string         m_ea_comment       = "TraderAI EA v1.0";
int            m_magic_number     = 123456;
ulong          m_ticks_processed  = 0;
ulong          m_orders_executed  = 0;

// Buffer for incoming data
uchar          m_recv_buffer[];

//+------------------------------------------------------------------+
//| Expert initialization function                                   |
//+------------------------------------------------------------------+
int OnInit()
{
   Print("TraderAI EA initializing...");
   Print("Server: " + AccountInfoString(ACCOUNT_SERVER));
   Print("Login: " + IntegerToString(AccountInfoInteger(ACCOUNT_LOGIN)));
   Print("Balance: " + DoubleToString(AccountInfoDouble(ACCOUNT_BALANCE), 2));
   
   m_trade.SetExpertMagicNumber(m_magic_number);
   m_trade.SetComment(m_ea_comment);
   
   // Start socket listener
   if(!StartSocketListener())
   {
      Print("Failed to start socket listener on port " + IntegerToString(SocketPort));
      return(INIT_FAILED);
   }
   
   Print("TraderAI EA initialized successfully. Listening on port " + IntegerToString(SocketPort));
   return(INIT_SUCCEEDED);
}

//+------------------------------------------------------------------+
//| Expert deinitialization function                                 |
//+------------------------------------------------------------------+
void OnDeinit(const int reason)
{
   Print("TraderAI EA shutting down. Reason: " + IntegerToString(reason));
   CloseSocketClient();
   if(m_listener != INVALID_HANDLE)
   {
      SocketClose(m_listener);
      m_listener = INVALID_HANDLE;
   }
   m_connected = false;
}

//+------------------------------------------------------------------+
//| Expert tick function                                             |
//+------------------------------------------------------------------+
void OnTick()
{
   m_ticks_processed++;
   
   // Handle socket connections
   AcceptNewConnection();
   
   // Process incoming commands
   if(m_socket != INVALID_HANDLE)
   {
      ProcessIncomingData();
      
      // Send heartbeat if needed
      if(TimeCurrent() - m_last_heartbeat >= HeartbeatInterval)
      {
         SendHeartbeat();
         m_last_heartbeat = TimeCurrent();
      }
   }
   else
   {
      // Try to reconnect periodically
      if(m_retry_count < MaxRetries && m_ticks_processed % 100 == 0)
      {
         m_retry_count++;
         Print("Reconnection attempt " + IntegerToString(m_retry_count) + " of " + IntegerToString(MaxRetries));
         StartSocketListener();
      }
   }
   
   // Push tick events for connected symbols
   if(m_connected && m_ticks_processed % 3 == 0)
   {
      SendTickEvent();
   }
}

//+------------------------------------------------------------------+
//| Socket functions                                                 |
//+------------------------------------------------------------------+
bool StartSocketListener()
{
   m_listener = SocketCreate();
   if(m_listener == INVALID_HANDLE)
   {
      Print("SocketCreate failed: " + IntegerToString(GetLastError()));
      return false;
   }
   
   if(!SocketBind(m_listener, SocketPort))
   {
      Print("SocketBind failed on port " + IntegerToString(SocketPort) + ": " + IntegerToString(GetLastError()));
      SocketClose(m_listener);
      m_listener = INVALID_HANDLE;
      return false;
   }
   
   if(!SocketListen(m_listener))
   {
      Print("SocketListen failed: " + IntegerToString(GetLastError()));
      SocketClose(m_listener);
      m_listener = INVALID_HANDLE;
      return false;
   }
   
   Print("Socket listener started on port " + IntegerToString(SocketPort));
   return true;
}

void AcceptNewConnection()
{
   if(m_listener == INVALID_HANDLE)
      return;
      
   uint peer;
   int new_socket = SocketAccept(m_listener, peer);
   
   if(new_socket != INVALID_HANDLE)
   {
      // Close existing connection if any
      if(m_socket != INVALID_HANDLE)
      {
         SocketClose(m_socket);
      }
      
      m_socket = new_socket;
      m_connected = true;
      m_retry_count = 0;
      m_last_heartbeat = TimeCurrent();
      
      Print("New client connected. Socket: " + IntegerToString(m_socket));
      
      // Send welcome message
      SendMessage("{\"event\":\"connected\",\"server\":\"" + AccountInfoString(ACCOUNT_SERVER) + 
                  "\",\"login\":" + IntegerToString(AccountInfoInteger(ACCOUNT_LOGIN)) + 
                  ",\"balance\":" + DoubleToString(AccountInfoDouble(ACCOUNT_BALANCE), 2) + "}");
   }
}

void CloseSocketClient()
{
   if(m_socket != INVALID_HANDLE)
   {
      SocketClose(m_socket);
      m_socket = INVALID_HANDLE;
   }
   m_connected = false;
}

//+------------------------------------------------------------------+
//| Data processing                                                  |
//+------------------------------------------------------------------+
void ProcessIncomingData()
{
   uchar data[];
   uint data_available = SocketIsReadable(m_socket);
   
   if(data_available == 0)
      return;
   
   // Read available data
   int bytes_read = SocketRead(m_socket, data, data_available, 100);
   if(bytes_read <= 0)
   {
      if(GetLastError() != 0)
      {
         Print("Socket read error: " + IntegerToString(GetLastError()));
         CloseSocketClient();
      }
      return;
   }
   
   // Append to receive buffer
   int old_size = ArraySize(m_recv_buffer);
   ArrayResize(m_recv_buffer, old_size + bytes_read);
   for(int i = 0; i < bytes_read; i++)
   {
      m_recv_buffer[old_size + i] = data[i];
   }
   
   // Process complete messages (separated by newlines)
   ProcessMessages();
}

void ProcessMessages()
{
   string full_message = CharArrayToString(m_recv_buffer);
   int newline_pos;
   
   while((newline_pos = StringFind(full_message, "\n")) >= 0)
   {
      string msg = StringSubstr(full_message, 0, newline_pos);
      string remaining = StringSubstr(full_message, newline_pos + 1);
      
      // Trim
      msg = StringTrimLeft(StringTrimRight(msg));
      
      if(StringLen(msg) > 0)
      {
         if(LogVerbose) Print("Received: " + msg);
         HandleCommand(msg);
      }
      
      full_message = remaining;
   }
   
   // Update buffer with remaining data
   ArrayResize(m_recv_buffer, StringLen(full_message));
   StringToCharArray(full_message, m_recv_buffer);
}

//+------------------------------------------------------------------+
//| Command handling                                                 |
//+------------------------------------------------------------------+
void HandleCommand(string json_str)
{
   string command = GetJsonValue(json_str, "command");
   
   if(command == "get_tick")
   {
      string symbol = GetJsonValue(json_str, "symbol");
      if(symbol == "") symbol = Symbol();
      HandleGetTick(symbol);
   }
   else if(command == "get_positions")
   {
      HandleGetPositions();
   }
   else if(command == "get_account_info")
   {
      HandleGetAccountInfo();
   }
   else if(command == "get_symbol_info")
   {
      string symbol = GetJsonValue(json_str, "symbol");
      if(symbol == "") symbol = Symbol();
      HandleGetSymbolInfo(symbol);
   }
   else if(command == "place_order")
   {
      HandlePlaceOrder(json_str);
   }
   else if(command == "modify_position")
   {
      HandleModifyPosition(json_str);
   }
   else if(command == "close_position")
   {
      HandleClosePosition(json_str);
   }
   else if(command == "close_all")
   {
      HandleCloseAll();
   }
   else if(command == "get_rates")
   {
      HandleGetRates(json_str);
   }
   else if(command == "ping")
   {
      SendMessage("{\"event\":\"pong\",\"timestamp\":" + IntegerToString(TimeCurrent()) + "}");
   }
   else if(command == "start_tick_stream")
   {
      SendMessage("{\"event\":\"tick_stream_started\",\"status\":\"ok\"}");
   }
   else if(command == "stop_tick_stream")
   {
      SendMessage("{\"event\":\"tick_stream_stopped\",\"status\":\"ok\"}");
   }
   else
   {
      SendMessage("{\"event\":\"error\",\"code\":\"UNKNOWN_COMMAND\",\"command\":\"" + command + "\"}");
   }
}

//+------------------------------------------------------------------+
//| Command handlers                                                 |
//+------------------------------------------------------------------+
void HandleGetTick(string symbol)
{
   if(!SymbolSelect(symbol, true))
   {
      SendError("Symbol not available", symbol);
      return;
   }
   
   MqlTick tick;
   if(!SymbolInfoTick(symbol, tick))
   {
      SendError("Cannot get tick", symbol);
      return;
   }
   
   string response = "{\"event\":\"tick\",\"symbol\":\"" + symbol + "\"," +
                     "\"bid\":" + DoubleToString(tick.bid, (int)SymbolInfoInteger(symbol, SYMBOL_DIGITS)) + "," +
                     "\"ask\":" + DoubleToString(tick.ask, (int)SymbolInfoInteger(symbol, SYMBOL_DIGITS)) + "," +
                     "\"spread\":" + IntegerToString(tick.spread) + "," +
                     "\"volume\":" + DoubleToString(tick.volume, 2) + "," +
                     "\"time\":" + IntegerToString(tick.time) + "}";
   SendMessage(response);
}

void HandleGetPositions()
{
   string json = "{\"event\":\"positions\",\"positions\":[";
   bool first = true;
   
   for(int i = PositionsTotal() - 1; i >= 0; i--)
   {
      if(m_position.SelectByIndex(i))
      {
         if(!first) json += ",";
         first = false;
         
         json += "{\"ticket\":" + IntegerToString(m_position.Ticket()) + "," +
                 "\"symbol\":\"" + m_position.Symbol() + "\"," +
                 "\"type\":\"" + (m_position.PositionType() == POSITION_TYPE_BUY ? "buy" : "sell") + "\"," +
                 "\"volume\":" + DoubleToString(m_position.Volume(), 2) + "," +
                 "\"open_price\":" + DoubleToString(m_position.PriceOpen(), (int)SymbolInfoInteger(m_position.Symbol(), SYMBOL_DIGITS)) + "," +
                 "\"current_price\":" + DoubleToString(m_position.PriceCurrent(), (int)SymbolInfoInteger(m_position.Symbol(), SYMBOL_DIGITS)) + "," +
                 "\"sl\":" + DoubleToString(m_position.StopLoss(), (int)SymbolInfoInteger(m_position.Symbol(), SYMBOL_DIGITS)) + "," +
                 "\"tp\":" + DoubleToString(m_position.TakeProfit(), (int)SymbolInfoInteger(m_position.Symbol(), SYMBOL_DIGITS)) + "," +
                 "\"profit\":" + DoubleToString(m_position.Profit(), 2) + "," +
                 "\"swap\":" + DoubleToString(m_position.Swap(), 2) + "," +
                 "\"open_time\":" + IntegerToString((int)m_position.Time()) + "}";
      }
   }
   
   json += "]}";
   SendMessage(json);
}

void HandleGetAccountInfo()
{
   string json = "{\"event\":\"account_info\"," +
                 "\"balance\":" + DoubleToString(AccountInfoDouble(ACCOUNT_BALANCE), 2) + "," +
                 "\"equity\":" + DoubleToString(AccountInfoDouble(ACCOUNT_EQUITY), 2) + "," +
                 "\"margin\":" + DoubleToString(AccountInfoDouble(ACCOUNT_MARGIN), 2) + "," +
                 "\"free_margin\":" + DoubleToString(AccountInfoDouble(ACCOUNT_MARGIN_FREE), 2) + "," +
                 "\"margin_level\":" + DoubleToString(AccountInfoDouble(ACCOUNT_MARGIN_LEVEL), 2) + "," +
                 "\"currency\":\"" + AccountInfoString(ACCOUNT_CURRENCY) + "\"," +
                 "\"server\":\"" + AccountInfoString(ACCOUNT_SERVER) + "\"," +
                 "\"login\":" + IntegerToString((int)AccountInfoInteger(ACCOUNT_LOGIN)) + "," +
                 "\"leverage\":" + IntegerToString((int)AccountInfoInteger(ACCOUNT_LEVERAGE)) + "," +
                 "\"trade_allowed\":" + (AccountInfoInteger(ACCOUNT_TRADE_ALLOWED) ? "true" : "false") + "}";
   SendMessage(json);
}

void HandleGetSymbolInfo(string symbol)
{
   if(!SymbolSelect(symbol, true))
   {
      SendError("Symbol not available", symbol);
      return;
   }
   
   string json = "{\"event\":\"symbol_info\",\"symbol\":\"" + symbol + "\"," +
                 "\"digits\":" + IntegerToString((int)SymbolInfoInteger(symbol, SYMBOL_DIGITS)) + "," +
                 "\"spread\":" + IntegerToString((int)SymbolInfoInteger(symbol, SYMBOL_SPREAD)) + "," +
                 "\"trade_mode\":" + IntegerToString((int)SymbolInfoInteger(symbol, SYMBOL_TRADE_MODE)) + "," +
                 "\"min_lot\":" + DoubleToString(SymbolInfoDouble(symbol, SYMBOL_VOLUME_MIN), 2) + "," +
                 "\"max_lot\":" + DoubleToString(SymbolInfoDouble(symbol, SYMBOL_VOLUME_MAX), 2) + "," +
                 "\"lot_step\":" + DoubleToString(SymbolInfoDouble(symbol, SYMBOL_VOLUME_STEP), 2) + "," +
                 "\"contract_size\":" + DoubleToString(SymbolInfoDouble(symbol, SYMBOL_TRADE_CONTRACT_SIZE), 0) + "," +
                 "\"point\":" + DoubleToString(SymbolInfoDouble(symbol, SYMBOL_POINT), 8) + "," +
                 "\"tick_size\":" + DoubleToString(SymbolInfoDouble(symbol, SYMBOL_TRADE_TICK_SIZE), 8) + "," +
                 "\"tick_value\":" + DoubleToString(SymbolInfoDouble(symbol, SYMBOL_TRADE_TICK_VALUE), 8) + "}";
   SendMessage(json);
}

void HandlePlaceOrder(string json_str)
{
   if(!EnableTrading)
   {
      SendMessage("{\"event\":\"error\",\"code\":\"TRADING_DISABLED\",\"message\":\"Trading is disabled\"}");
      return;
   }
   
   string symbol = GetJsonValue(json_str, "symbol");
   string type_str = GetJsonValue(json_str, "type");
   double volume = StringToDouble(GetJsonValue(json_str, "volume"));
   double sl = StringToDouble(GetJsonValue(json_str, "sl"));
   double tp = StringToDouble(GetJsonValue(json_str, "tp"));
   string comment = GetJsonValue(json_str, "comment");
   if(comment == "") comment = m_ea_comment;
   
   if(symbol == "" || volume <= 0)
   {
      SendError("Invalid order parameters", symbol);
      return;
   }
   
   if(!SymbolSelect(symbol, true))
   {
      SendError("Symbol not available", symbol);
      return;
   }
   
   ENUM_ORDER_TYPE order_type;
   if(type_str == "buy" || type_str == "0")
      order_type = ORDER_TYPE_BUY;
   else if(type_str == "sell" || type_str == "1")
      order_type = ORDER_TYPE_SELL;
   else
   {
      SendError("Invalid order type", symbol);
      return;
   }
   
   MqlTick tick;
   if(!SymbolInfoTick(symbol, tick))
   {
      SendError("Cannot get price", symbol);
      return;
   }
   
   double price = (order_type == ORDER_TYPE_BUY) ? tick.ask : tick.bid;
   double sl_price = (sl > 0) ? sl : 0;
   double tp_price = (tp > 0) ? tp : 0;
   
   m_trade.SetExpertMagicNumber(m_magic_number);
   m_trade.SetComment(comment);
   
   int deviation = 20;
   bool result;
   
   if(order_type == ORDER_TYPE_BUY)
      result = m_trade.Buy(volume, symbol, price, sl_price, tp_price, comment);
   else
      result = m_trade.Sell(volume, symbol, price, sl_price, tp_price, comment);
   
   if(result && m_trade.ResultOrder() > 0)
   {
      m_orders_executed++;
      string response = "{\"event\":\"order_filled\",\"ticket\":" + IntegerToString((int)m_trade.ResultOrder()) + "," +
                        "\"symbol\":\"" + symbol + "\"," +
                        "\"type\":\"" + type_str + "\"," +
                        "\"volume\":" + DoubleToString(volume, 2) + "," +
                        "\"price\":" + DoubleToString(price, (int)SymbolInfoInteger(symbol, SYMBOL_DIGITS)) + "," +
                        "\"sl\":" + DoubleToString(sl_price, (int)SymbolInfoInteger(symbol, SYMBOL_DIGITS)) + "," +
                        "\"tp\":" + DoubleToString(tp_price, (int)SymbolInfoInteger(symbol, SYMBOL_DIGITS)) + "," +
                        "\"comment\":\"" + m_trade.ResultComment() + "\"}";
      SendMessage(response);
      
      // Also send position_open event
      SendMessage("{\"event\":\"position_open\",\"ticket\":" + IntegerToString((int)m_trade.ResultOrder()) + 
                  ",\"symbol\":\"" + symbol + "\"}");
   }
   else
   {
      string error = "Order failed: " + IntegerToString(m_trade.ResultRetcode()) + 
                     " - " + m_trade.ResultRetcodeDescription();
      Print(error);
      SendMessage("{\"event\":\"error\",\"code\":\"ORDER_FAILED\",\"message\":\"" + error + "\",\"symbol\":\"" + symbol + "\"}");
   }
}

void HandleModifyPosition(string json_str)
{
   if(!EnableTrading)
   {
      SendMessage("{\"event\":\"error\",\"code\":\"TRADING_DISABLED\",\"message\":\"Trading is disabled\"}");
      return;
   }
   
   ulong ticket = (ulong)StringToInteger(GetJsonValue(json_str, "ticket"));
   double sl = StringToDouble(GetJsonValue(json_str, "sl"));
   double tp = StringToDouble(GetJsonValue(json_str, "tp"));
   
   if(ticket == 0)
   {
      SendError("Invalid ticket", "");
      return;
   }
   
   if(!m_position.SelectByTicket(ticket))
   {
      SendError("Position not found", "");
      return;
   }
   
   int digits = (int)SymbolInfoInteger(m_position.Symbol(), SYMBOL_DIGITS);
   if(sl <= 0) sl = m_position.StopLoss();
   if(tp <= 0) tp = m_position.TakeProfit();
   
   m_trade.SetExpertMagicNumber(m_magic_number);
   
   if(m_trade.PositionModify(ticket, sl, tp))
   {
      string response = "{\"event\":\"position_modify\",\"ticket\":" + IntegerToString((int)ticket) + "," +
                        "\"sl\":" + DoubleToString(sl, digits) + "," +
                        "\"tp\":" + DoubleToString(tp, digits) + "}";
      SendMessage(response);
   }
   else
   {
      SendMessage("{\"event\":\"error\",\"code\":\"MODIFY_FAILED\",\"message\":\"" + 
                  m_trade.ResultRetcodeDescription() + "\"}");
   }
}

void HandleClosePosition(string json_str)
{
   if(!EnableTrading)
   {
      SendMessage("{\"event\":\"error\",\"code\":\"TRADING_DISABLED\",\"message\":\"Trading is disabled\"}");
      return;
   }
   
   ulong ticket = (ulong)StringToInteger(GetJsonValue(json_str, "ticket"));
   
   if(ticket == 0)
   {
      SendError("Invalid ticket", "");
      return;
   }
   
   if(!m_position.SelectByTicket(ticket))
   {
      SendError("Position not found", "");
      return;
   }
   
   m_trade.SetExpertMagicNumber(m_magic_number);
   
   if(m_trade.PositionClose(ticket))
   {
      string response = "{\"event\":\"position_close\",\"ticket\":" + IntegerToString((int)ticket) + 
                        ",\"profit\":" + DoubleToString(m_position.Profit(), 2) + "}";
      SendMessage(response);
   }
   else
   {
      SendMessage("{\"event\":\"error\",\"code\":\"CLOSE_FAILED\",\"message\":\"" + 
                  m_trade.ResultRetcodeDescription() + "\"}");
   }
}

void HandleCloseAll()
{
   if(!EnableTrading)
   {
      SendMessage("{\"event\":\"error\",\"code\":\"TRADING_DISABLED\",\"message\":\"Trading is disabled\"}");
      return;
   }
   
   int closed = 0;
   string errors = "";
   
   for(int i = PositionsTotal() - 1; i >= 0; i--)
   {
      if(m_position.SelectByIndex(i))
      {
         if(m_trade.PositionClose(m_position.Ticket()))
         {
            closed++;
         }
         else
         {
            if(errors != "") errors += ",";
            errors += "\"" + m_position.Symbol() + ":" + m_trade.ResultRetcodeDescription() + "\"";
         }
      }
   }
   
   string response = "{\"event\":\"close_all\",\"closed\":" + IntegerToString(closed) + 
                     ",\"errors\":[" + errors + "]}";
   SendMessage(response);
}

void HandleGetRates(string json_str)
{
   string symbol = GetJsonValue(json_str, "symbol");
   if(symbol == "") symbol = Symbol();
   
   string tf_str = GetJsonValue(json_str, "timeframe");
   int tf;
   if(tf_str == "1") tf = PERIOD_M1;
   else if(tf_str == "5") tf = PERIOD_M5;
   else if(tf_str == "15") tf = PERIOD_M15;
   else if(tf_str == "60" || tf_str == "H1") tf = PERIOD_H1;
   else if(tf_str == "240" || tf_str == "H4") tf = PERIOD_H4;
   else if(tf_str == "1440" || tf_str == "D1") tf = PERIOD_D1;
   else tf = PERIOD_M15;
   
   int count = (int)StringToInteger(GetJsonValue(json_str, "count"));
   if(count <= 0 || count > 1000) count = 100;
   
   MqlRates rates[];
   ArraySetAsSeries(rates, true);
   int obtained = CopyRates(symbol, tf, 0, count, rates);
   
   if(obtained <= 0)
   {
      SendError("Failed to get rates", symbol);
      return;
   }
   
   string json = "{\"event\":\"rates\",\"symbol\":\"" + symbol + "\",\"timeframe\":" + IntegerToString(tf) + 
                 ",\"count\":" + IntegerToString(obtained) + ",\"rates\":[";
   
   for(int i = 0; i < obtained; i++)
   {
      if(i > 0) json += ",";
      json += "{\"time\":" + IntegerToString((int)rates[i].time) + "," +
              "\"open\":" + DoubleToString(rates[i].open, (int)SymbolInfoInteger(symbol, SYMBOL_DIGITS)) + "," +
              "\"high\":" + DoubleToString(rates[i].high, (int)SymbolInfoInteger(symbol, SYMBOL_DIGITS)) + "," +
              "\"low\":" + DoubleToString(rates[i].low, (int)SymbolInfoInteger(symbol, SYMBOL_DIGITS)) + "," +
              "\"close\":" + DoubleToString(rates[i].close, (int)SymbolInfoInteger(symbol, SYMBOL_DIGITS)) + "," +
              "\"volume\":" + DoubleToString(rates[i].tick_volume, 0) + "," +
              "\"spread\":" + IntegerToString(rates[i].spread) + "}";
   }
   
   json += "]}";
   SendMessage(json);
}

//+------------------------------------------------------------------+
//| Event sending                                                    |
//+------------------------------------------------------------------+
void SendTickEvent()
{
   // Send tick for chart symbol
   string symbol = Symbol();
   MqlTick tick;
   if(SymbolInfoTick(symbol, tick))
   {
      string msg = "{\"event\":\"tick\",\"symbol\":\"" + symbol + "\"," +
                   "\"bid\":" + DoubleToString(tick.bid, (int)SymbolInfoInteger(symbol, SYMBOL_DIGITS)) + "," +
                   "\"ask\":" + DoubleToString(tick.ask, (int)SymbolInfoInteger(symbol, SYMBOL_DIGITS)) + "," +
                   "\"spread\":" + IntegerToString(tick.spread) + "," +
                   "\"volume\":" + DoubleToString(tick.volume, 2) + "," +
                   "\"time\":" + IntegerToString(tick.time) + "}";
      SocketSend(m_socket, msg);
   }
}

void SendHeartbeat()
{
   string msg = "{\"event\":\"heartbeat\",\"timestamp\":" + IntegerToString(TimeCurrent()) + 
                ",\"ticks_processed\":" + IntegerToString(m_ticks_processed) + 
                ",\"orders_executed\":" + IntegerToString(m_orders_executed) + "}";
   SocketSend(m_socket, msg);
}

void SendError(string message, string symbol)
{
   string json = "{\"event\":\"error\",\"code\":\"COMMAND_ERROR\",\"message\":\"" + message + "\"";
   if(symbol != "") json += ",\"symbol\":\"" + symbol + "\"";
   json += "}";
   SendMessage(json);
}

//+------------------------------------------------------------------+
//| Message sending                                                  |
//+------------------------------------------------------------------+
void SendMessage(string json_str)
{
   if(m_socket == INVALID_HANDLE)
      return;
   
   // Add newline terminator for message framing
   json_str += "\n";
   
   if(!SocketSend(m_socket, json_str))
   {
      Print("Socket send failed: " + IntegerToString(GetLastError()));
      CloseSocketClient();
   }
   else
   {
      if(LogVerbose) Print("Sent: " + json_str);
   }
}

//+------------------------------------------------------------------+
//| JSON helper — simple parser for single-level JSON                |
//+------------------------------------------------------------------+
string GetJsonValue(string json, string key)
{
   string search = "\"" + key + "\":";
   int pos = StringFind(json, search);
   if(pos < 0) return "";
   
   pos += StringLen(search);
   int end_pos;
   
   // Skip whitespace
   while(pos < StringLen(json) && (json[pos] == ' ' || json[pos] == '\t'))
      pos++;
   
   if(pos >= StringLen(json)) return "";
   
   // String value
   if(json[pos] == '"')
   {
      pos++;
      end_pos = StringFind(json, "\"", pos);
      if(end_pos < 0) return "";
      return StringSubstr(json, pos, end_pos - pos);
   }
   
   // Numeric or boolean value
   end_pos = pos;
   while(end_pos < StringLen(json) && 
         (json[end_pos] == '-' || json[end_pos] == '.' || 
          (json[end_pos] >= '0' && json[end_pos] <= '9') ||
          json[end_pos] == 'e' || json[end_pos] == 'E' ||
          json[end_pos] == '+' ||
          json[end_pos] == 't' || json[end_pos] == 'f' ||
          json[end_pos] == 'n'))
   {
      end_pos++;
   }
   
   if(end_pos > pos)
   {
      string val = StringSubstr(json, pos, end_pos - pos);
      // Handle true/false/null
      if(val == "true") return "true";
      if(val == "false") return "false";
      if(val == "null") return "";
      return val;
   }
   
   return "";
}
//+------------------------------------------------------------------+
