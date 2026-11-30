#include <Arduino.h>
#include <Preferences.h>
#include <SPI.h>
#include <math.h>

// ============================================================================
// 1. Verified Hardware Pin Definitions (Seeed Studio XIAO ESP32-C3)
// ============================================================================
constexpr uint8_t PIN_V_FWD  = D0;   // GPIO2 (ADC1_CH2) - Physical Pin 1
constexpr uint8_t PIN_V_REV  = D1;   // GPIO3 (ADC1_CH3) - Physical Pin 2
constexpr uint8_t PIN_RCK    = D3;   // GPIO5            - Physical Pin 4 -> U4/U5 Pin 12
constexpr uint8_t PIN_SRCK   = D8;   // GPIO8 (SPI SCK)  - Physical Pin 9 -> U4/U5 Pin 13
constexpr uint8_t PIN_SER_IN = D10;  // GPIO10 (MOSI)    - Physical Pin 11 -> U4 Pin 3

// ============================================================================
// 2. RF Coupler, Calibration & Memory Constants
// ============================================================================
constexpr float COUPLER_RATIO      = 10.0f;  // 10:1 BN-43-202 Tandem Match
constexpr float ADC_DIVIDER_RATIO  = 2.0f;   // 32.4k / 32.4k 2:1 divider (R3-R6)
constexpr float DIODE_DROP_V       = 0.25f;  // 1N5711 Schottky forward drop
constexpr float ADC_CAL_SCALE      = 1.00f;  // Trim against KX3 + 50-ohm dummy load
constexpr float MIN_TUNE_POWER_W   = 3.0f;   // Minimum carrier power to sense SWR
constexpr float MAX_TUNE_POWER_W   = 25.0f;  // Protect G2RL contacts during switching
constexpr float TARGET_SWR         = 1.35f;  // Stop auto-tune once SWR <= 1.35:1
constexpr float MAX_SAVE_SWR       = 2.20f;  // Only save matches <= 2.20:1 to NVS
constexpr uint16_t RELAY_SETTLE_MS = 8;      // Omron G2RL operate/release (~5-7ms)
constexpr uint32_t MEM_BIN_KHZ     = 25;     // 25 kHz memory segment resolution

// ============================================================================
// 3. ATU State & Non-Volatile Memory Storage
// ============================================================================
struct AtuState {
    uint32_t vfo_khz   = 14074;
    uint8_t u4_l_mask  = 0x00;
    uint8_t u5_c_mask  = 0x00;
    float fwd_watts    = 0.0f;
    float ref_watts    = 0.0f;
    float swr          = 1.0f;
    bool tuning        = false;
    bool manual_bypass = false;
};

AtuState atu;
Preferences prefs;
uint32_t last_telemetry_ms = 0;
char serial_buf[64];
size_t serial_idx = 0;

// ============================================================================
// 4. Shift Register Driver (U4 -> U5 Daisy-Chained TPIC6B595N)
// ============================================================================
void applyRelays(uint8_t u4_mask, uint8_t u5_mask) {
    atu.u4_l_mask = u4_mask;
    atu.u5_c_mask = u5_mask;

    SPI.beginTransaction(SPISettings(1000000, MSBFIRST, SPI_MODE0));
    digitalWrite(PIN_RCK, LOW);
    SPI.transfer(u5_mask);  // U5 is downstream of U4
    SPI.transfer(u4_mask);
    digitalWrite(PIN_RCK, HIGH);
    SPI.endTransaction();

    delay(RELAY_SETTLE_MS);
}

// ============================================================================
// 5. NVS Frequency-Memory Helpers (25 kHz Bins)
// ============================================================================
uint32_t getFreqBinKhz(uint32_t freq_khz) {
    return (freq_khz / MEM_BIN_KHZ) * MEM_BIN_KHZ;
}

void makeMemKey(uint32_t bin_khz, char* buf, size_t len) {
    snprintf(buf, len, "f%lu", (unsigned long)bin_khz);
}

bool loadMemoryForFreq(uint32_t freq_khz, uint8_t& out_u4, uint8_t& out_u5, uint32_t& matched_bin) {
    uint32_t center_bin = getFreqBinKhz(freq_khz);
    const int32_t offsets[] = {0, -25, 25, -50, 50, -75, 75, -100, 100};

    for (int32_t off : offsets) {
        int32_t candidate = (int32_t)center_bin + off;
        if (candidate < 1800 || candidate > 30000) continue;

        char key[12];
        makeMemKey((uint32_t)candidate, key, sizeof(key));
        if (prefs.isKey(key)) {
            uint16_t packed = prefs.getUShort(key, 0xFFFF);
            if (packed != 0xFFFF) {
                out_u4 = (uint8_t)((packed >> 8) & 0xFF);
                out_u5 = (uint8_t)((packed & 0xFF) | 0x80);  // Ensure K17 active bit is set
                matched_bin = (uint32_t)candidate;
                return true;
            }
        }
    }
    return false;
}

void saveMemoryForFreq(uint32_t freq_khz, uint8_t u4_mask, uint8_t u5_mask) {
    uint32_t bin = getFreqBinKhz(freq_khz);
    char key[12];
    makeMemKey(bin, key, sizeof(key));
    uint16_t packed = ((uint16_t)u4_mask << 8) | (uint16_t)(u5_mask | 0x80);
    prefs.putUShort(key, packed);
}

// ============================================================================
// 6. Tandem Match SWR & Power Measurement
// ============================================================================
void measureSwr() {
    constexpr int SAMPLES = 32;
    uint32_t sum_fwd_mv = 0;
    uint32_t sum_ref_mv = 0;

    for (int i = 0; i < SAMPLES; i++) {
        sum_fwd_mv += analogReadMilliVolts(PIN_V_FWD);
        sum_ref_mv += analogReadMilliVolts(PIN_V_REV);
    }

    float v_fwd_adc = (sum_fwd_mv / (float)SAMPLES) / 1000.0f;
    float v_ref_adc = (sum_ref_mv / (float)SAMPLES) / 1000.0f;

    float v_fwd_peak = (v_fwd_adc > 0.015f)
        ? ((v_fwd_adc * ADC_DIVIDER_RATIO) + DIODE_DROP_V) * COUPLER_RATIO * ADC_CAL_SCALE
        : 0.0f;

    float v_ref_peak = (v_ref_adc > 0.015f)
        ? ((v_ref_adc * ADC_DIVIDER_RATIO) + DIODE_DROP_V) * COUPLER_RATIO * ADC_CAL_SCALE
        : 0.0f;

    atu.fwd_watts = (v_fwd_peak * v_fwd_peak) / 100.0f;
    atu.ref_watts = (v_ref_peak * v_ref_peak) / 100.0f;

    if (atu.fwd_watts < 0.2f) {
        atu.swr = 1.0f;
    } else {
        float rho = sqrtf(fminf(atu.ref_watts / atu.fwd_watts, 0.99f));
        atu.swr = (1.0f + rho) / fmaxf(1.0f - rho, 0.01f);
    }
}

// ============================================================================
// 7. Three-Stage Smart Auto-Tune (Warm-Start Memory -> Coarse -> Fine)
// ============================================================================
void runAutoTune() {
    measureSwr();
    if (atu.fwd_watts < MIN_TUNE_POWER_W) {
        Serial.println("ERR:LOW_PWR");
        return;
    }
    if (atu.fwd_watts > MAX_TUNE_POWER_W) {
        Serial.println("ERR:HIGH_PWR_PROTECT");
        return;
    }

    atu.manual_bypass = false;
    atu.tuning = true;
    float best_swr = 99.0f;
    uint8_t best_u4 = 0x00;
    uint8_t best_u5 = 0x80;  // Bit 7 = 1 engages ATU (K17 active)
    bool warm_hit = false;

    // Stage 0: Check prior NVS memory for this frequency (or adjacent bin)
    uint8_t mem_u4 = 0, mem_u5 = 0;
    uint32_t mem_bin = 0;
    if (loadMemoryForFreq(atu.vfo_khz, mem_u4, mem_u5, mem_bin)) {
        uint8_t mem_topo = mem_u4 & 0x80;
        int mem_l = mem_u4 & 0x7F;
        int mem_c = mem_u5 & 0x7F;

        const int deltas[] = {0, -1, 1, -2, 2};
        for (int dl : deltas) {
            int l_try = constrain(mem_l + dl, 0, 127);
            for (int dc : deltas) {
                int c_try = constrain(mem_c + dc, 0, 127);
                applyRelays(mem_topo | (uint8_t)l_try, 0x80 | (uint8_t)c_try);
                measureSwr();

                if (atu.fwd_watts < MIN_TUNE_POWER_W) {
                    atu.tuning = false;
                    applyRelays(best_u4, best_u5);
                    Serial.println("ERR:TX_DROPPED");
                    return;
                }

                if (atu.swr < best_swr) {
                    best_swr = atu.swr;
                    best_u4 = mem_topo | (uint8_t)l_try;
                    best_u5 = 0x80 | (uint8_t)c_try;
                }
                if (best_swr <= TARGET_SWR) {
                    warm_hit = true;
                    break;
                }
            }
            if (warm_hit) break;
        }
    }

    // Stage 1: Full Coarse Sweep (only if prior memory didn't already hit TARGET_SWR)
    if (!warm_hit) {
        for (uint8_t topo = 0; topo <= 1; topo++) {
            uint8_t topo_bit = (topo << 7);

            for (uint8_t l_val = 0; l_val < 128; l_val += 4) {
                for (uint8_t c_val = 0; c_val < 128; c_val += 4) {
                    applyRelays(topo_bit | l_val, 0x80 | c_val);
                    measureSwr();

                    if (atu.fwd_watts < MIN_TUNE_POWER_W) {
                        atu.tuning = false;
                        applyRelays(best_u4, best_u5);
                        Serial.println("ERR:TX_DROPPED");
                        return;
                    }

                    if (atu.swr < best_swr) {
                        best_swr = atu.swr;
                        best_u4 = topo_bit | l_val;
                        best_u5 = 0x80 | c_val;
                    }
                    if (best_swr <= TARGET_SWR) break;
                }
                if (best_swr <= TARGET_SWR) break;
            }
            if (best_swr <= TARGET_SWR) break;
        }

        // Stage 2: Fine-tune +/- 3 steps around best coarse L and C values
        uint8_t base_topo = best_u4 & 0x80;
        int base_l = best_u4 & 0x7F;
        int base_c = best_u5 & 0x7F;

        for (int dl = -3; dl <= 3; dl++) {
            int l_try = constrain(base_l + dl, 0, 127);
            for (int dc = -3; dc <= 3; dc++) {
                int c_try = constrain(base_c + dc, 0, 127);
                applyRelays(base_topo | (uint8_t)l_try, 0x80 | (uint8_t)c_try);
                measureSwr();

                if (atu.fwd_watts < MIN_TUNE_POWER_W) {
                    atu.tuning = false;
                    applyRelays(best_u4, best_u5);
                    Serial.println("ERR:TX_DROPPED");
                    return;
                }

                if (atu.swr < best_swr) {
                    best_swr = atu.swr;
                    best_u4 = base_topo | (uint8_t)l_try;
                    best_u5 = 0x80 | (uint8_t)c_try;
                }
            }
        }
    }

    applyRelays(best_u4, best_u5);
    atu.tuning = false;

    if (best_swr <= MAX_SAVE_SWR) {
        saveMemoryForFreq(atu.vfo_khz, best_u4, best_u5);
    }

    Serial.printf("TUNED:U4=%02X,U5=%02X,SWR=%.2f,SRC=%s\n",
                  best_u4, best_u5, best_swr, warm_hit ? "MEM" : "SWEEP");
}

// ============================================================================
// 8. Non-Blocking Serial Command Handler
// ============================================================================
void processCommandLine(char* line) {
    // Trim leading whitespace
    while (*line == ' ' || *line == '\t' || *line == '\r') line++;
    // Convert to uppercase in-place
    for (char* p = line; *p; ++p) {
        *p = (char)toupper((unsigned char)*p);
    }
    if (*line == '\0') return;

    if (strncmp(line, "FREQ ", 5) == 0) {
        float mhz = atof(line + 5);
        if (mhz >= 1.5f && mhz <= 35.0f) {
            uint32_t new_khz = (uint32_t)lroundf(mhz * 1000.0f);
            uint32_t old_bin = getFreqBinKhz(atu.vfo_khz);
            uint32_t new_bin = getFreqBinKhz(new_khz);
            atu.vfo_khz = new_khz;

            if (!atu.manual_bypass && new_bin != old_bin) {
                uint8_t u4 = 0, u5 = 0;
                uint32_t matched_bin = 0;
                if (loadMemoryForFreq(new_khz, u4, u5, matched_bin)) {
                    applyRelays(u4, u5);
                    Serial.printf("MEM:RECALLED,%lu,U4=%02X,U5=%02X\n",
                                  (unsigned long)matched_bin, u4, u5);
                }
            }
        }
    } else if (strncmp(line, "SET ", 4) == 0) {
        unsigned int u4 = 0, u5 = 0;
        if (sscanf(line + 4, "%x %x", &u4, &u5) == 2) {
            atu.manual_bypass = ((u5 & 0x80) == 0);
            applyRelays((uint8_t)u4, (uint8_t)u5);
            if (!atu.manual_bypass) {
                saveMemoryForFreq(atu.vfo_khz, atu.u4_l_mask, atu.u5_c_mask);
            }
            Serial.printf("ACK:SET,%02X,%02X\n", atu.u4_l_mask, atu.u5_c_mask);
        }
    } else if (strcmp(line, "TUNE") == 0) {
        runAutoTune();
    } else if (strcmp(line, "BYPASS") == 0) {
        atu.manual_bypass = true;
        applyRelays(0x00, 0x00);
        Serial.println("ACK:BYPASS");
    } else if (strcmp(line, "MEMCLEAR") == 0) {
        prefs.clear();
        Serial.println("ACK:MEMCLEAR");
    } else if (strcmp(line, "PING") == 0) {
        Serial.println("PONG:HYPERION_ATU_V1");
    }
}

void pollSerial() {
    while (Serial.available() > 0) {
        char c = (char)Serial.read();
        if (c == '\n') {
            serial_buf[serial_idx] = '\0';
            processCommandLine(serial_buf);
            serial_idx = 0;
        } else if (c != '\r') {
            if (serial_idx < sizeof(serial_buf) - 1) {
                serial_buf[serial_idx++] = c;
            } else {
                // Overflow protection: reset line buffer
                serial_idx = 0;
            }
        }
    }
}

void setup() {
    Serial.begin(115200);
    analogReadResolution(12);
    analogSetAttenuation(ADC_11db);

    pinMode(PIN_RCK, OUTPUT);
    digitalWrite(PIN_RCK, LOW);

    prefs.begin("atu-mem", false);

    SPI.begin(PIN_SRCK, -1, PIN_SER_IN, PIN_RCK);
    applyRelays(0x00, 0x00);
}

void loop() {
    pollSerial();

    uint32_t now = millis();
    if (now - last_telemetry_ms >= 50) {
        last_telemetry_ms = now;
        measureSwr();
        Serial.printf("TEL:%.1f,%.1f,%.2f,%02X,%02X,%d\n",
                      atu.fwd_watts,
                      atu.ref_watts,
                      atu.swr,
                      atu.u4_l_mask,
                      atu.u5_c_mask,
                      atu.tuning ? 1 : 0);
    }
}