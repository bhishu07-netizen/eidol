/*
  EIDOL — body firmware
  ESP32 dev board + HX1230 96x68 LCD (+ optional LD2410 presence radar)

  The body is EIDOL's presence on your desk: a living eye that shows what EIDOL is doing,
  wakes when you sit down, sleeps when you leave, and has a physical mute button (BOOT).
  The brain stays on your Mac; this board talks to it over Wi-Fi.

  Libraries (Arduino IDE > Library Manager):  U8g2  (by olikraus)
  Board: "ESP32 Dev Module"   (Boards Manager: "esp32" by Espressif)

  Wiring (HX1230 -> ESP32):
    VCC -> 3V3      GND -> GND
    CLK -> GPIO18   DIN -> GPIO23   CE -> GPIO5   RST -> GPIO4
    BL  -> GPIO15   (backlight, used for the glow)
  Optional LD2410 radar:  VCC -> 5V (VIN), GND -> GND, OUT -> GPIO27, then set HAS_RADAR to 1
*/

#include <WiFi.h>
#include <HTTPClient.h>
#include <U8g2lib.h>

// ======================= EDIT THESE (start.command prints the last three) =======================
const char* WIFI_SSID   = "YOUR_WIFI_NAME";
const char* WIFI_PASS   = "YOUR_WIFI_PASSWORD";
const char* EIDOL_HOST  = "192.168.1.10";
const int   EIDOL_PORT  = 7777;
const char* EIDOL_TOKEN = "PASTE_TOKEN_HERE";
#define HAS_RADAR      0     // 1 if an LD2410 OUT pin is wired to RADAR_PIN
#define BL_ACTIVE_LOW  0     // 1 if your backlight turns ON when BL is LOW
// ================================================================================================

#define PIN_CLK    18
#define PIN_DIN    23
#define PIN_CE      5
#define PIN_RST     4
#define PIN_BL     15
#define RADAR_PIN  27
#define BUTTON_PIN  0        // the BOOT button on the dev board

U8G2_HX1230_96X68_F_3W_SW_SPI u8g2(U8G2_R0, PIN_CLK, PIN_DIN, PIN_CE, PIN_RST);

// ---------------- shared state between the network task and the drawing loop ----------------
portMUX_TYPE mux = portMUX_INITIALIZER_UNLOCKED;
char gMode[16] = "boot";
char gLine[32] = "waking up";
volatile bool gLinked = false;
volatile bool gButtonPressed = false;

// ---------------- network task (runs on core 0 so the eye never stutters) ----------------
String baseUrl(const char* path) {
  return String("http://") + EIDOL_HOST + ":" + EIDOL_PORT + path + "?token=" + EIDOL_TOKEN;
}

void netTask(void*) {
  HTTPClient http;
  unsigned long lastRadarSend = 0;
  int lastRadar = -1;
  for (;;) {
    if (WiFi.status() != WL_CONNECTED) {
      gLinked = false;
      portENTER_CRITICAL(&mux); strcpy(gMode, "offline"); strcpy(gLine, "no wifi"); portEXIT_CRITICAL(&mux);
      WiFi.reconnect();
      vTaskDelay(pdMS_TO_TICKS(3000));
      continue;
    }
    // 1. what is EIDOL doing?
    http.setTimeout(1500);
    http.begin(baseUrl("/api/body"));
    int code = http.GET();
    if (code == 200) {
      String s = http.getString();
      int bar = s.indexOf('|');
      String mode = bar >= 0 ? s.substring(0, bar) : s;
      String line = bar >= 0 ? s.substring(bar + 1) : "";
      portENTER_CRITICAL(&mux);
      strncpy(gMode, mode.c_str(), sizeof(gMode) - 1); gMode[sizeof(gMode) - 1] = 0;
      strncpy(gLine, line.c_str(), sizeof(gLine) - 1); gLine[sizeof(gLine) - 1] = 0;
      portEXIT_CRITICAL(&mux);
      gLinked = true;
    } else {
      gLinked = false;
      portENTER_CRITICAL(&mux);
      strcpy(gMode, "offline");
      strcpy(gLine, code == 403 ? "bad token" : "mac asleep?");
      portEXIT_CRITICAL(&mux);
    }
    http.end();

    // 2. physical mute button
    if (gButtonPressed) {
      gButtonPressed = false;
      http.begin(baseUrl("/api/body/button"));
      http.POST("");
      http.end();
    }

    // 3. presence radar
#if HAS_RADAR
    int r = digitalRead(RADAR_PIN);
    if (r != lastRadar || millis() - lastRadarSend > 20000) {
      lastRadar = r; lastRadarSend = millis();
      http.begin(baseUrl("/api/body/presence") + "&present=" + (r ? "1" : "0"));
      http.POST("");
      http.end();
    }
#endif
    vTaskDelay(pdMS_TO_TICKS(400));
  }
}

// ---------------- the eye ----------------
const int CX = 48, CY = 29, RX = 30;
float openness = 0;          // 0 closed .. 1 open
float px = 0, py = 0;        // pupil offset
float tx = 0, ty = 0;        // pupil target
unsigned long nextBlink = 0, blinkStart = 0, nextGlance = 0;
float glow = 0;

void backlight(float v) {    // 0..1
  v = constrain(v, 0.0f, 1.0f);
  int duty = (int)(v * 255);
  analogWrite(PIN_BL, BL_ACTIVE_LOW ? 255 - duty : duty);
}

void drawEye(float open, float pupilR, bool wide) {
  int ry = (int)(open * (wide ? 18 : 15));
  if (ry < 1) {                                // closed: a soft lid line
    u8g2.drawHLine(CX - RX, CY, RX * 2);
    u8g2.drawPixel(CX - RX - 1, CY - 1);
    u8g2.drawPixel(CX + RX + 1, CY - 1);
    return;
  }
  u8g2.drawEllipse(CX, CY, RX, ry, U8G2_DRAW_ALL);
  if (ry > pupilR) {
    float maxX = RX - pupilR - 3, maxY = max(0.0f, ry - pupilR - 2.0f);
    int x = CX + (int)constrain(px, -maxX, maxX);
    int y = CY + (int)constrain(py, -maxY, maxY);
    u8g2.drawCircle(x, y, (int)pupilR + 3);   // iris ring
    u8g2.drawDisc(x, y, (int)pupilR);         // pupil
    u8g2.setDrawColor(0);
    u8g2.drawDisc(x - 2, y - 2, 1);           // glint
    u8g2.setDrawColor(1);
  }
}

void setup() {
  pinMode(BUTTON_PIN, INPUT_PULLUP);
#if HAS_RADAR
  pinMode(RADAR_PIN, INPUT);
#endif
  pinMode(PIN_BL, OUTPUT);
  backlight(0.4);
  u8g2.begin();
  u8g2.setContrast(140);
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  xTaskCreatePinnedToCore(netTask, "net", 6144, NULL, 1, NULL, 0);
  randomSeed(esp_random());
}

void loop() {
  static bool lastBtn = HIGH;
  static unsigned long btnAt = 0;
  bool b = digitalRead(BUTTON_PIN);
  if (b == LOW && lastBtn == HIGH && millis() - btnAt > 300) { gButtonPressed = true; btnAt = millis(); }
  lastBtn = b;

  char mode[16], line[32];
  portENTER_CRITICAL(&mux); strcpy(mode, gMode); strcpy(line, gLine); portEXIT_CRITICAL(&mux);
  unsigned long now = millis();
  float t = now / 1000.0f;

  float targetOpen = 1, pupilR = 6, glowTarget = 0.5;
  bool wide = false;
  bool canBlink = true;

  if (!strcmp(mode, "sleeping") || !strcmp(mode, "offline") || !strcmp(mode, "boot")) {
    targetOpen = 0; canBlink = false; glowTarget = 0.08 + 0.06 * sin(t * 1.2);
  } else if (!strcmp(mode, "muted")) {
    targetOpen = 0; canBlink = false; glowTarget = 0.03;
  } else if (!strcmp(mode, "listening")) {
    pupilR = 8; wide = true; tx = 0; ty = -2; glowTarget = 0.9;
  } else if (!strcmp(mode, "thinking")) {
    targetOpen = 0.6; pupilR = 5; tx = cos(t * 4) * 9; ty = sin(t * 4) * 3; glowTarget = 0.5 + 0.3 * sin(t * 5);
  } else if (!strcmp(mode, "speaking")) {
    pupilR = 6 + 1.5 * fabs(sin(t * 9)); tx = 0; ty = 0; glowTarget = 0.6 + 0.35 * fabs(sin(t * 9));
  } else if (!strcmp(mode, "attention")) {
    wide = true; pupilR = 7; tx = 0; ty = 0; glowTarget = (int(t * 4) % 2) ? 1.0 : 0.4;
  } else {  // idle: alive, glancing around
    if (now > nextGlance) {
      tx = random(-14, 15); ty = random(-4, 5);
      nextGlance = now + random(1500, 4500);
    }
    glowTarget = 0.45;
  }

  // blinking
  if (canBlink && now > nextBlink) { blinkStart = now; nextBlink = now + random(2500, 6500); }
  float blink = 1;
  if (canBlink && now - blinkStart < 160) blink = fabs(((now - blinkStart) / 80.0f) - 1.0f);

  openness += (targetOpen - openness) * 0.18f;
  px += (tx - px) * 0.25f;
  py += (ty - py) * 0.25f;
  glow += (glowTarget - glow) * 0.15f;
  backlight(glow);

  u8g2.clearBuffer();
  drawEye(openness * blink, pupilR, wide);

  if (!strcmp(mode, "sleeping")) {                        // floating z's
    int zy = 14 - (int)(fmod(t * 6, 10));
    u8g2.setFont(u8g2_font_5x7_tr);
    u8g2.drawStr(78, zy + 6, "z");
    u8g2.drawStr(84, zy, "z");
  }
  if (!strcmp(mode, "muted")) u8g2.drawLine(CX - 22, CY + 10, CX + 22, CY - 10);
  if (!strcmp(mode, "attention")) { u8g2.drawBox(88, 8, 3, 12); u8g2.drawBox(88, 23, 3, 3); }

  u8g2.setFont(u8g2_font_5x7_tr);                         // status line
  int w = u8g2.getStrWidth(line);
  u8g2.drawStr((96 - w) / 2, 66, line);
  if (!gLinked) u8g2.drawFrame(0, 0, 3, 3);
  u8g2.sendBuffer();
  delay(33);
}
