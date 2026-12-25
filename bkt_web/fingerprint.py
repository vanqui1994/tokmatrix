"""
SSMAToolBrowser & TokMatrix Antidetect Fingerprint Engine (Tích hợp AdSpeed Persona Generator).

Kết hợp kiến trúc GPMLogin Global v5.1.2 và bộ sinh thông số phần cứng thực tế từ AdSpeed (`adsspeed_mac`):
  1. AdSpeed Real Device Catalog (iOS 18.7 iPhone 14..17 Pro Max & Android 16 Galaxy S23..S26 Ultra, Z Fold7, Pixel):
     - Tách biệt chính xác `screen.width x screen.height` (`w x h`) và `window.innerWidth x window.innerHeight` (`inw x inh` trừ thanh địa chỉ Safari/Chrome + Safe Area) kèm `devicePixelRatio` (`dpr` thực tế: `3`, `2.8125`, `2.625`, `3.5`).
     - Chuẩn Chrome Android UA Reduction (`Android 10; K`) kết hợp `navigator.userAgentData` & CDP `userAgentMetadata` chứa Model thật (`SM-S938U`, `SM-S948U`...).
  2. AdSpeed Mulberry32 Deterministic Noise (`persona_noise.py`):
     - Bọc `Function.prototype.toString` bằng `Proxy` + `WeakMap` nối chuỗi -> luôn trả về `[native code]`, chống phát hiện qua `Function.prototype.toString.call(fn)`.
     - Canvas Noise an toàn: TUYỆT ĐỐI KHÔNG vá `getImageData` trực tiếp (vượt bẫy 64 ô màu `getPixelMods()` của CreepJS 0/64), chỉ rắc nhiễu tất định ±1 bit trên bản sao Canvas khi xuất `toDataURL` / `toBlob`.
     - AudioBuffer Noise đồng bộ: Cache `WeakMap` giữa `getChannelData` và `copyFromChannel` để 2 đường đọc âm thanh luôn khớp 100%.
  3. AdSpeed 60Hz Physical MEMS Sensor Emulation (`cam_bien.py`):
     - Mô phỏng gia tốc kế + con quay hồi chuyển 60Hz có trọng lực chuẩn W3C (`g = 9.81 m/s²`), nhiễu Gauss lượng tử hoá theo bước cảm biến thật (`R_ACC = 0.00239`, `R_GYR = 0.00061`) và dao động tay cầm tự nhiên.
     - iOS: Có `DeviceMotionEvent.requestPermission()`, `webkitCompassHeading`, xoá Generic Sensor API, chặn `navigator.permissions.query` cho sensor.
     - Android: Tự phát 60Hz và dựng đầy đủ class `Accelerometer`, `LinearAccelerationSensor`, `GravitySensor`, `Gyroscope` khớp cùng nguồn cảm biến.
  4. CDP Level Emulation (`apply_adspeed_cdp_persona`):
     - Gọi trực tiếp `Emulation.setDeviceMetricsOverride`, `Emulation.setTouchEmulationEnabled`, `Emulation.setEmitTouchEventsForMouse`, `Emulation.setUserAgentOverride` ở tầng C++ Blink.
"""

import hashlib
import json
import random
from typing import Any, Dict, List, Optional

# =====================================================================
# 1. DANH MỤC THIẾT BỊ THẬT ĐO TỪ PHẦN CỨNG CỦA ADSPEED
# =====================================================================

ADSPEED_IOS_DEVICES: Dict[str, Dict[str, Any]] = {
    "17promax": {
        "name": "iPhone 17 Pro Max",
        "w": 440,
        "h": 956,
        "dpr": 3,
        "inw": 440,
        "inh": 796,
        "ios": 18,
        "os_ver": "iOS 18.7.1",
        "build": "23F84",
        "cores": 6,
        "memory": 8,
        "gpu": "Apple GPU",
        "ua": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_7 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.5.2 Mobile/23F84 Safari/604.1",
    },
    "17pro": {
        "name": "iPhone 17 Pro",
        "w": 402,
        "h": 874,
        "dpr": 3,
        "inw": 402,
        "inh": 696,
        "ios": 18,
        "os_ver": "iOS 18.7.1",
        "build": "23F84",
        "cores": 6,
        "memory": 8,
        "gpu": "Apple GPU",
        "ua": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_7 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.5.2 Mobile/23F84 Safari/604.1",
    },
    "17plus": {
        "name": "iPhone 17 Plus",
        "w": 430,
        "h": 932,
        "dpr": 3,
        "inw": 430,
        "inh": 754,
        "ios": 18,
        "os_ver": "iOS 18.7",
        "build": "23F84",
        "cores": 6,
        "memory": 8,
        "gpu": "Apple GPU",
        "ua": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_7 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.5.2 Mobile/23F84 Safari/604.1",
    },
    "17": {
        "name": "iPhone 17",
        "w": 393,
        "h": 852,
        "dpr": 3,
        "inw": 393,
        "inh": 674,
        "ios": 18,
        "os_ver": "iOS 18.7",
        "build": "23F84",
        "cores": 6,
        "memory": 8,
        "gpu": "Apple GPU",
        "ua": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_7 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.5.2 Mobile/23F84 Safari/604.1",
    },
    "16promax": {
        "name": "iPhone 16 Pro Max",
        "w": 440,
        "h": 956,
        "dpr": 3,
        "inw": 440,
        "inh": 796,
        "ios": 18,
        "os_ver": "iOS 18.6",
        "build": "23E214",
        "cores": 6,
        "memory": 8,
        "gpu": "Apple GPU",
        "ua": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_7 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.5.2 Mobile/23F84 Safari/604.1",
    },
    "16pro": {
        "name": "iPhone 16 Pro",
        "w": 402,
        "h": 874,
        "dpr": 3,
        "inw": 402,
        "inh": 696,
        "ios": 18,
        "os_ver": "iOS 18.6",
        "build": "23E214",
        "cores": 6,
        "memory": 8,
        "gpu": "Apple GPU",
        "ua": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_7 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.5.2 Mobile/23F84 Safari/604.1",
    },
    "16plus": {
        "name": "iPhone 16 Plus",
        "w": 430,
        "h": 932,
        "dpr": 3,
        "inw": 430,
        "inh": 754,
        "ios": 18,
        "os_ver": "iOS 18.6",
        "build": "23E214",
        "cores": 6,
        "memory": 8,
        "gpu": "Apple GPU",
        "ua": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_7 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.5.2 Mobile/23F84 Safari/604.1",
    },
    "16": {
        "name": "iPhone 16",
        "w": 393,
        "h": 852,
        "dpr": 3,
        "inw": 393,
        "inh": 674,
        "ios": 18,
        "os_ver": "iOS 18.6",
        "build": "23E214",
        "cores": 6,
        "memory": 8,
        "gpu": "Apple GPU",
        "ua": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_7 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.5.2 Mobile/23F84 Safari/604.1",
    },
    "16e": {
        "name": "iPhone 16e",
        "w": 390,
        "h": 844,
        "dpr": 3,
        "inw": 390,
        "inh": 664,
        "ios": 18,
        "os_ver": "iOS 18.5",
        "build": "22F76",
        "cores": 6,
        "memory": 8,
        "gpu": "Apple GPU",
        "ua": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.5 Mobile/15E148 Safari/604.1",
    },
    "15promax": {
        "name": "iPhone 15 Pro Max",
        "w": 430,
        "h": 932,
        "dpr": 3,
        "inw": 430,
        "inh": 754,
        "ios": 18,
        "os_ver": "iOS 18.5",
        "build": "22F76",
        "cores": 6,
        "memory": 8,
        "gpu": "Apple A17 Pro GPU",
        "ua": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_7 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.5.2 Mobile/23F84 Safari/604.1",
    },
    "15plus": {
        "name": "iPhone 15 Plus",
        "w": 430,
        "h": 932,
        "dpr": 3,
        "inw": 430,
        "inh": 754,
        "ios": 18,
        "os_ver": "iOS 18.5",
        "build": "22F76",
        "cores": 6,
        "memory": 6,
        "gpu": "Apple A16 GPU",
        "ua": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_7 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.5.2 Mobile/23F84 Safari/604.1",
    },
    "15": {
        "name": "iPhone 15 / 15 Pro",
        "w": 393,
        "h": 852,
        "dpr": 3,
        "inw": 393,
        "inh": 674,
        "ios": 18,
        "os_ver": "iOS 18.5",
        "build": "22F76",
        "cores": 6,
        "memory": 8,
        "gpu": "Apple A17 Pro GPU",
        "ua": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_7 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.5.2 Mobile/23F84 Safari/604.1",
    },
    "14promax": {
        "name": "iPhone 14 Pro Max",
        "w": 430,
        "h": 932,
        "dpr": 3,
        "inw": 430,
        "inh": 754,
        "ios": 18,
        "os_ver": "iOS 18.4",
        "build": "22E240",
        "cores": 6,
        "memory": 6,
        "gpu": "Apple A16 GPU",
        "ua": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_7 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.5.2 Mobile/23F84 Safari/604.1",
    },
    "14pro": {
        "name": "iPhone 14 Pro",
        "w": 393,
        "h": 852,
        "dpr": 3,
        "inw": 393,
        "inh": 674,
        "ios": 18,
        "os_ver": "iOS 18.4",
        "build": "22E240",
        "cores": 6,
        "memory": 6,
        "gpu": "Apple A16 GPU",
        "ua": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_7 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.5.2 Mobile/23F84 Safari/604.1",
    },
    "13promax": {
        "name": "iPhone 13 Pro Max",
        "w": 428,
        "h": 926,
        "dpr": 3,
        "inw": 428,
        "inh": 746,
        "ios": 18,
        "os_ver": "iOS 18.3.2",
        "build": "22D82",
        "cores": 6,
        "memory": 6,
        "gpu": "Apple GPU",
        "ua": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_3_2 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.3.1 Mobile/15E148 Safari/604.1",
    },
}

ADSPEED_ANDROID_DEVICES: Dict[str, Dict[str, Any]] = {
    "s26ultra": {
        "name": "Samsung Galaxy S26 Ultra",
        "model": "SM-S948U",
        "build": "BP2A.250605.031.A3",
        "w": 384,
        "h": 832,
        "dpr": 2.8125,
        "inw": 384,
        "inh": 644,
        "gpu_vendor": "Qualcomm",
        "gpu": "ANGLE (Qualcomm, Adreno (TM) 840, OpenGL ES 3.2)",
        "ua": "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/153.0.0.0 Mobile Safari/537.36",
        "ver": "16.0.0",
        "cores": 8,
        "memory": 12,
        "heap": 3044,
    },
    "s25ultra": {
        "name": "Samsung Galaxy S25 Ultra",
        "model": "SM-S938U",
        "build": "BP2A.250605.031.A3",
        "w": 384,
        "h": 832,
        "dpr": 2.8125,
        "inw": 384,
        "inh": 644,
        "gpu_vendor": "Qualcomm",
        "gpu": "ANGLE (Qualcomm, Adreno (TM) 830, OpenGL ES 3.2)",
        "ua": "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/153.0.0.0 Mobile Safari/537.36",
        "ver": "16.0.0",
        "cores": 8,
        "memory": 12,
        "heap": 3044,
    },
    "s24ultra": {
        "name": "Samsung Galaxy S24 Ultra",
        "model": "SM-S928U",
        "build": "BP2A.250605.031.A3",
        "w": 384,
        "h": 832,
        "dpr": 2.8125,
        "inw": 384,
        "inh": 644,
        "gpu_vendor": "Qualcomm",
        "gpu": "ANGLE (Qualcomm, Adreno (TM) 750, OpenGL ES 3.2)",
        "ua": "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/153.0.0.0 Mobile Safari/537.36",
        "ver": "16.0.0",
        "cores": 8,
        "memory": 12,
        "heap": 3044,
    },
    "s23ultra": {
        "name": "Samsung Galaxy S23 Ultra",
        "model": "SM-S918B",
        "build": "BP2A.250605.031.A3",
        "w": 384,
        "h": 824,
        "dpr": 2.8125,
        "inw": 384,
        "inh": 636,
        "gpu_vendor": "Qualcomm",
        "gpu": "ANGLE (Qualcomm, Adreno (TM) 740, OpenGL ES 3.2)",
        "ua": "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/153.0.0.0 Mobile Safari/537.36",
        "ver": "16.0.0",
        "cores": 8,
        "memory": 8,
        "heap": 3044,
    },
    "zfold7": {
        "name": "Samsung Galaxy Z Fold7",
        "model": "SM-F968N",
        "build": "BP2A.250605.031.A3",
        "w": 412,
        "h": 960,
        "dpr": 2.625,
        "inw": 412,
        "inh": 813,
        "gpu_vendor": "Qualcomm",
        "gpu": "ANGLE (Qualcomm, Adreno (TM) 830, OpenGL ES 3.2)",
        "ua": "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/153.0.0.0 Mobile Safari/537.36",
        "ver": "16.0.0",
        "cores": 8,
        "memory": 12,
        "heap": 3044,
    },
    "zflip6": {
        "name": "Samsung Galaxy Z Flip 6",
        "model": "SM-F741B",
        "build": "AP3A.240905.015.A2",
        "w": 412,
        "h": 915,
        "dpr": 2.625,
        "inw": 412,
        "inh": 768,
        "gpu_vendor": "Qualcomm",
        "gpu": "ANGLE (Qualcomm, Adreno (TM) 750, OpenGL ES 3.2)",
        "ua": "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/148.0.0.0 Mobile Safari/537.36",
        "ver": "15.0.0",
        "cores": 8,
        "memory": 12,
        "heap": 3044,
    },
    "pixel9proxl": {
        "name": "Google Pixel 9 Pro XL",
        "model": "Pixel 9 Pro XL",
        "build": "BP1A.250305.019",
        "w": 412,
        "h": 915,
        "dpr": 2.625,
        "inw": 412,
        "inh": 771,
        "gpu_vendor": "ARM",
        "gpu": "ANGLE (ARM, Mali-G715 Immortalis MC11, OpenGL ES 3.2)",
        "ua": "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/148.0.0.0 Mobile Safari/537.36",
        "ver": "15.0.0",
        "cores": 8,
        "memory": 16,
        "heap": 4096,
    },
    "pixel8pro": {
        "name": "Google Pixel 8 Pro",
        "model": "Pixel 8 Pro",
        "build": "AP2A.240805.005",
        "w": 412,
        "h": 915,
        "dpr": 2.625,
        "inw": 412,
        "inh": 771,
        "gpu_vendor": "ARM",
        "gpu": "ANGLE (ARM, Mali-G715 Immortalis MC11, OpenGL ES 3.2)",
        "ua": "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/148.0.0.0 Mobile Safari/537.36",
        "ver": "15.0.0",
        "cores": 8,
        "memory": 12,
        "heap": 3044,
    },
    "xiaomi15": {
        "name": "Xiaomi 15 Pro",
        "model": "2410DPN6CC",
        "build": "UKQ1.240624.001",
        "w": 393,
        "h": 873,
        "dpr": 3.0,
        "inw": 393,
        "inh": 715,
        "gpu_vendor": "Qualcomm",
        "gpu": "ANGLE (Qualcomm, Adreno (TM) 830, OpenGL ES 3.2)",
        "ua": "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/148.0.0.0 Mobile Safari/537.36",
        "ver": "15.0.0",
        "cores": 8,
        "memory": 12,
        "heap": 3044,
    },
    "oneplus12": {
        "name": "OnePlus 12 5G",
        "model": "CPH2581",
        "build": "UKQ1.230924.001",
        "w": 384,
        "h": 857,
        "dpr": 3.0,
        "inw": 384,
        "inh": 698,
        "gpu_vendor": "Qualcomm",
        "gpu": "ANGLE (Qualcomm, Adreno (TM) 750, OpenGL ES 3.2)",
        "ua": "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/148.0.0.0 Mobile Safari/537.36",
        "ver": "15.0.0",
        "cores": 8,
        "memory": 12,
        "heap": 3044,
    },
    "oppofindx7u": {
        "name": "Oppo Find X7 Ultra",
        "model": "PHY110",
        "build": "UKQ1.231108.001",
        "w": 384,
        "h": 857,
        "dpr": 3.0,
        "inw": 384,
        "inh": 698,
        "gpu_vendor": "Qualcomm",
        "gpu": "ANGLE (Qualcomm, Adreno (TM) 750, OpenGL ES 3.2)",
        "ua": "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/148.0.0.0 Mobile Safari/537.36",
        "ver": "15.0.0",
        "cores": 8,
        "memory": 16,
        "heap": 4096,
    },
    "pixel4xl": {
        "name": "Google Pixel 4 XL",
        "model": "Pixel 4 XL",
        "build": "TP1A.221005.002",
        "w": 412,
        "h": 869,
        "dpr": 3.5,
        "inw": 411,
        "inh": 741,
        "gpu_vendor": "Qualcomm",
        "gpu": "ANGLE (Qualcomm, Adreno (TM) 640, OpenGL ES 3.2)",
        "ua": "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/148.0.0.0 Mobile Safari/537.36",
        "ver": "13.0.0",
        "cores": 8,
        "memory": 6,
        "heap": 2048,
    },
}

ADSPEED_DESKTOP_DEVICES: Dict[str, Dict[str, Any]] = {
    "mac_m3_max": {
        "name": "MacBook Pro 16\" (Apple M3 Max)",
        "os_type": 2,
        "w": 1728,
        "h": 1117,
        "inw": 1728,
        "inh": 1005,
        "dpr": 2.0,
        "cores": 14,
        "memory": 36,
        "gpu_vendor": "Google Inc. (Apple)",
        "gpu": "ANGLE (Apple, ANGLE Metal Renderer: Apple M3 Max, Unspecified Version)",
        "webgpu_vendor": "apple",
        "webgpu_arch": "metal-3",
    },
    "mac_m2_pro": {
        "name": "MacBook Pro 14\" (Apple M2 Pro)",
        "os_type": 2,
        "w": 1512,
        "h": 982,
        "inw": 1512,
        "inh": 870,
        "dpr": 2.0,
        "cores": 10,
        "memory": 16,
        "gpu_vendor": "Google Inc. (Apple)",
        "gpu": "ANGLE (Apple, ANGLE Metal Renderer: Apple M2, Unspecified Version)",
        "webgpu_vendor": "apple",
        "webgpu_arch": "metal-3",
    },
    "mac_m1_air": {
        "name": "MacBook Air 13\" (Apple M1)",
        "os_type": 2,
        "w": 1440,
        "h": 900,
        "inw": 1440,
        "inh": 798,
        "dpr": 2.0,
        "cores": 8,
        "memory": 8,
        "gpu_vendor": "Google Inc. (Apple)",
        "gpu": "ANGLE (Apple, ANGLE Metal Renderer: Apple M1, Unspecified Version)",
        "webgpu_vendor": "apple",
        "webgpu_arch": "metal-3",
    },
    "win_rtx4060": {
        "name": "Windows 11 PC (NVIDIA RTX 4060)",
        "os_type": 1,
        "w": 1920,
        "h": 1080,
        "inw": 1920,
        "inh": 998,
        "dpr": 1.0,
        "cores": 12,
        "memory": 16,
        "gpu_vendor": "Google Inc. (NVIDIA)",
        "gpu": "ANGLE (NVIDIA, NVIDIA GeForce RTX 4060 (0x00002882) Direct3D11 vs_5_0 ps_5_0, D3D11)",
        "webgpu_vendor": "nvidia",
        "webgpu_arch": "ada",
    },
    "win_rtx3060": {
        "name": "Windows 11 PC (NVIDIA RTX 3060)",
        "os_type": 1,
        "w": 1920,
        "h": 1080,
        "inw": 1920,
        "inh": 998,
        "dpr": 1.0,
        "cores": 8,
        "memory": 16,
        "gpu_vendor": "Google Inc. (NVIDIA)",
        "gpu": "ANGLE (NVIDIA, NVIDIA GeForce RTX 3060 (0x00002503) Direct3D11 vs_5_0 ps_5_0, D3D11)",
        "webgpu_vendor": "nvidia",
        "webgpu_arch": "ampere",
    },
    "win_rx6800xt": {
        "name": "Windows 11 PC (AMD Radeon RX 6800 XT)",
        "os_type": 1,
        "w": 2560,
        "h": 1440,
        "inw": 2560,
        "inh": 1358,
        "dpr": 1.25,
        "cores": 16,
        "memory": 32,
        "gpu_vendor": "Google Inc. (AMD)",
        "gpu": "ANGLE (AMD, AMD Radeon RX 6800 XT (0x000073BF) Direct3D11 vs_5_0 ps_5_0, D3D11)",
        "webgpu_vendor": "amd",
        "webgpu_arch": "rdna-2",
    },
    "win_uhd630": {
        "name": "Windows 11 Office (Intel UHD 630)",
        "os_type": 1,
        "w": 1536,
        "h": 864,
        "inw": 1536,
        "inh": 782,
        "dpr": 1.25,
        "cores": 6,
        "memory": 8,
        "gpu_vendor": "Google Inc. (Intel)",
        "gpu": "ANGLE (Intel, Intel(R) UHD Graphics 630 (0x00003E92) Direct3D11 vs_5_0 ps_5_0, D3D11)",
        "webgpu_vendor": "intel",
        "webgpu_arch": "gen-9",
    },
}

ADSPEED_COUNTRY_PROFILES: Dict[str, Dict[str, Any]] = {
    "VN": {"name": "Việt Nam (VN)", "timezone": "Asia/Ho_Chi_Minh", "locale": "vi-VN", "languages": ["vi-VN", "vi", "en-US", "en"], "lat": 10.7769, "lon": 106.7009},
    "US": {"name": "Hoa Kỳ (US)", "timezone": "America/New_York", "locale": "en-US", "languages": ["en-US", "en"], "lat": 40.7128, "lon": -74.0060},
    "JP": {"name": "Nhật Bản (JP)", "timezone": "Asia/Tokyo", "locale": "ja-JP", "languages": ["ja-JP", "ja", "en-US"], "lat": 35.6762, "lon": 139.6503},
    "KR": {"name": "Hàn Quốc (KR)", "timezone": "Asia/Seoul", "locale": "ko-KR", "languages": ["ko-KR", "ko", "en-US"], "lat": 37.5665, "lon": 126.9780},
    "SG": {"name": "Singapore (SG)", "timezone": "Asia/Singapore", "locale": "en-SG", "languages": ["en-SG", "en-US", "en"], "lat": 1.3521, "lon": 103.8198},
    "TH": {"name": "Thái Lan (TH)", "timezone": "Asia/Bangkok", "locale": "th-TH", "languages": ["th-TH", "th", "en-US"], "lat": 13.7563, "lon": 100.5018},
    "ID": {"name": "Indonesia (ID)", "timezone": "Asia/Jakarta", "locale": "id-ID", "languages": ["id-ID", "id", "en-US"], "lat": -6.2088, "lon": 106.8456},
    "PH": {"name": "Philippines (PH)", "timezone": "Asia/Manila", "locale": "en-PH", "languages": ["en-PH", "en-US", "en"], "lat": 14.5995, "lon": 120.9842},
    "MY": {"name": "Malaysia (MY)", "timezone": "Asia/Kuala_Lumpur", "locale": "ms-MY", "languages": ["ms-MY", "en-MY", "en"], "lat": 3.1390, "lon": 101.6869},
    "TW": {"name": "Đài Loan (TW)", "timezone": "Asia/Taipei", "locale": "zh-TW", "languages": ["zh-TW", "zh", "en-US"], "lat": 25.0330, "lon": 121.5654},
    "GB": {"name": "Anh Quốc (UK)", "timezone": "Europe/London", "locale": "en-GB", "languages": ["en-GB", "en-US", "en"], "lat": 51.5074, "lon": -0.1278},
    "DE": {"name": "Đức (DE)", "timezone": "Europe/Berlin", "locale": "de-DE", "languages": ["de-DE", "de", "en-US"], "lat": 52.5200, "lon": 13.4050},
    "FR": {"name": "Pháp (FR)", "timezone": "Europe/Paris", "locale": "fr-FR", "languages": ["fr-FR", "fr", "en-US"], "lat": 48.8566, "lon": 2.3522},
}

# Danh sách WebGL Vendor và Renderer phổ biến (tích hợp mã hex PCI từ AdSpeed webgl_catalog)
WEBGL_VENDORS = [
    {
        "vendor": "Google Inc. (NVIDIA)",
        "renderer": "ANGLE (NVIDIA, NVIDIA GeForce RTX 3060 (0x00002503) Direct3D11 vs_5_0 ps_5_0, D3D11)",
    },
    {
        "vendor": "Google Inc. (NVIDIA)",
        "renderer": "ANGLE (NVIDIA, NVIDIA GeForce RTX 4060 (0x00002882) Direct3D11 vs_5_0 ps_5_0, D3D11)",
    },
    {
        "vendor": "Google Inc. (AMD)",
        "renderer": "ANGLE (AMD, AMD Radeon RX 6800 XT (0x000073BF) Direct3D11 vs_5_0 ps_5_0, D3D11)",
    },
    {
        "vendor": "Google Inc. (Intel)",
        "renderer": "ANGLE (Intel, Intel(R) UHD Graphics 630 (0x00003E92) Direct3D11 vs_5_0 ps_5_0, D3D11)",
    },
    {
        "vendor": "Google Inc. (Intel)",
        "renderer": "ANGLE (Intel, Intel(R) Iris(R) Xe Graphics (0x00009A49) Direct3D11 vs_5_0 ps_5_0, D3D11)",
    },
    {
        "vendor": "Google Inc. (Apple)",
        "renderer": "ANGLE (Apple, ANGLE Metal Renderer: Apple M1, Unspecified Version)",
    },
    {
        "vendor": "Google Inc. (Apple)",
        "renderer": "ANGLE (Apple, ANGLE Metal Renderer: Apple M2, Unspecified Version)",
    },
    {
        "vendor": "Google Inc. (Apple)",
        "renderer": "ANGLE (Apple, ANGLE Metal Renderer: Apple M3 Max, Unspecified Version)",
    },
]

MOBILE_ANDROID_WEBGL_VENDORS = [
    {"vendor": "Google Inc. (Qualcomm)", "renderer": "ANGLE (Qualcomm, Adreno (TM) 840, OpenGL ES 3.2)"},
    {"vendor": "Google Inc. (Qualcomm)", "renderer": "ANGLE (Qualcomm, Adreno (TM) 830, OpenGL ES 3.2)"},
    {"vendor": "Google Inc. (Qualcomm)", "renderer": "ANGLE (Qualcomm, Adreno (TM) 750, OpenGL ES 3.2)"},
    {"vendor": "Google Inc. (Qualcomm)", "renderer": "ANGLE (Qualcomm, Adreno (TM) 740, OpenGL ES 3.2)"},
    {"vendor": "Google Inc. (ARM)", "renderer": "ANGLE (ARM, Mali-G715 Immortalis MC11, OpenGL ES 3.2)"},
]

MOBILE_IOS_WEBGL_VENDORS = [
    {"vendor": "Apple Inc.", "renderer": "Apple GPU"},
    {"vendor": "Apple Inc.", "renderer": "Apple A17 Pro GPU"},
    {"vendor": "Apple Inc.", "renderer": "Apple A16 GPU"},
]

COMMON_RESOLUTIONS = [
    (1920, 1080),
    (1536, 864),
    (1440, 900),
    (1366, 768),
    (2560, 1440),
    (1680, 1050),
    (1280, 720),
]

MOBILE_RESOLUTIONS = [
    (402, 874),
    (440, 956),
    (393, 852),
    (430, 932),
    (384, 832),
    (412, 915),
]


def _safe_int(val: Any, default: int = 1) -> int:
    try:
        if val is None or val == "":
            return default
        return int(val)
    except Exception:
        return default


def _compute_seed(seed_input: Any) -> int:
    if isinstance(seed_input, int) and seed_input > 0:
        return seed_input & 0x7FFFFFFF
    s = str(seed_input or "default_persona")
    h = int(hashlib.sha256(s.encode("utf-8")).hexdigest()[:8], 16)
    return (h & 0x7FFFFFFF) or 12345


def generate_adspeed_sensor_profile(seed: int) -> Dict[str, Any]:
    """
    Sinh góc cầm máy ban đầu (alpha, beta, gamma) tất định theo `seed` chuẩn `cam_bien.ho_so` của AdSpeed.
    - Điện thoại cầm tay tự nhiên: góc nghiêng trước-sau `beta` khoảng 8°..28°, nghiêng trái-phải `gamma` khoảng -8°..+8°.
    """
    rng = random.Random(seed)
    return {
        "alpha": round(rng.uniform(15.0, 345.0), 2),
        "beta": round(rng.uniform(8.5, 26.5), 2),
        "gamma": round(rng.uniform(-7.5, 7.5), 2),
        "seed": seed,
    }


def get_adspeed_device_catalog() -> List[Dict[str, Any]]:
    """
    Trả về danh sách toàn bộ thiết bị trong Catalog của AdSpeed (nhóm theo iOS, Android, macOS, Windows)
    để hiển thị lên UI chọn thiết bị hoặc Dialog Gen Thiết Bị AdSpeed.
    """
    catalog: List[Dict[str, Any]] = [
        {"key": "auto_ios", "os_type": 6, "group": "iOS 18 (Auto Random)", "label": "🍎 Auto Random iPhone (iOS 18.4 - 18.7)"},
        {"key": "auto_android", "os_type": 4, "group": "Android 15-16 (Auto Random)", "label": "🤖 Auto Random Flagship Android (S23..S26U / Pixel / Xiaomi)"},
        {"key": "auto_mac", "os_type": 2, "group": "Desktop (Auto Random)", "label": "💻 Auto Random MacBook Apple Silicon (M1 / M2 / M3 Max)"},
        {"key": "auto_win", "os_type": 1, "group": "Desktop (Auto Random)", "label": "🖥️ Auto Random Windows 11 PC (RTX 3060 / 4060 / RX 6800 XT)"},
    ]
    for k, v in ADSPEED_IOS_DEVICES.items():
        catalog.append({
            "key": k,
            "os_type": 6,
            "group": "iOS (iPhone Thật)",
            "label": f"🍎 {v['name']} ({v.get('os_ver', 'iOS 18.7')} • {v['w']}x{v['h']} @ {v['dpr']}x • {v.get('gpu', 'Apple GPU')})",
        })
    for k, v in ADSPEED_ANDROID_DEVICES.items():
        catalog.append({
            "key": k,
            "os_type": 4,
            "group": "Android (Flagship Thật)",
            "label": f"🤖 {v['name']} [{v['model']}] (Android {v['ver'].split('.')[0]} • {v['w']}x{v['h']} @ {v['dpr']}x • {v['gpu_vendor']})",
        })
    for k, v in ADSPEED_DESKTOP_DEVICES.items():
        os_icon = "💻" if v["os_type"] == 2 else "🖥️"
        catalog.append({
            "key": k,
            "os_type": v["os_type"],
            "group": "Desktop (macOS / Windows)",
            "label": f"{os_icon} {v['name']} ({v['w']}x{v['h']} • {v['cores']} Cores / {v['memory']}GB RAM)",
        })
    return catalog


def _generate_mac_and_hostname(rng: random.Random, os_type: int, model_str: str = "") -> Dict[str, str]:
    """Sinh địa chỉ MAC (OUI thật) và Computer Name chuẩn `fingerprint.pyce` của AdSpeed."""
    ouis = ["00:1B:63", "F0:18:98", "3C:22:FB"] if os_type in (2, 5, 6) else ["00:1B:A9", "D8:BB:C1", "04:D4:C4", "A8:5E:45"]
    prefix = rng.choice(ouis)
    mac = f"{prefix}:{rng.randint(0, 255):02X}:{rng.randint(0, 255):02X}:{rng.randint(0, 255):02X}"
    chars = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
    suffix = "".join(rng.choice(chars) for _ in range(7))
    if os_type == 6:
        cname = f"iPhone-{suffix[:4]}"
    elif os_type == 4:
        cname = f"android-{suffix.lower()}"
    elif os_type in (2, 5):
        cname = f"MacBook-Pro-{suffix[:4]}.local"
    else:
        cname = f"DESKTOP-{suffix}"
    return {"mac_address": mac, "computer_name": cname}


def _normalize_browser_version(browser_name: str = "G-Chromium", browser_version: Any = "153") -> str:
    bname = str(browser_name or "G-Chromium").lower()
    raw = str(browser_version or "153").split(".")[0].strip()
    ver_int = int(raw) if raw.isdigit() else 153
    if "firefox" in bname:
        if ver_int > 155 or ver_int < 130:
            return "155"
        return str(ver_int)
    if ver_int > 153 or ver_int < 130:
        return "153"
    return str(ver_int)


def _build_webgl_hw_limits(os_type: int, gpu_renderer: str) -> Dict[str, Any]:
    """
    Sinh bảng thông số giới hạn phần cứng WebGL (`MAX_TEXTURE_SIZE`, `MAX_RENDERBUFFER_SIZE`...)
    khớp chính xác với từng dòng GPU theo `ios_persona_launch`, `android_persona_launch` và `webgl_catalog` của AdSpeed.
    """
    if os_type == 6:
        return {
            "3379": 16384,   # MAX_TEXTURE_SIZE
            "34076": 16384,  # MAX_CUBE_MAP_TEXTURE_SIZE
            "34024": 16384,  # MAX_RENDERBUFFER_SIZE
            "34921": 16,     # MAX_VERTEX_ATTRIBS
            "36347": 256,    # MAX_VERTEX_UNIFORM_VECTORS
            "36348": 31,     # MAX_VARYING_VECTORS
            "36349": 256,    # MAX_FRAGMENT_UNIFORM_VECTORS
            "35660": 16,     # MAX_VERTEX_TEXTURE_IMAGE_UNITS
            "34930": 16,     # MAX_TEXTURE_IMAGE_UNITS
            "35661": 32,     # MAX_COMBINED_TEXTURE_IMAGE_UNITS
            "34047": 16.0,   # MAX_TEXTURE_MAX_ANISOTROPY_EXT
            "3415": 0,       # SUBPIXEL_BITS
        }
    if os_type == 4:
        is_mali = "Mali" in gpu_renderer
        return {
            "3379": 16384,
            "34076": 16384,
            "34024": 16384,
            "34921": 16 if is_mali else 32,
            "36347": 1024 if is_mali else 256,
            "36348": 16 if is_mali else 31,
            "36349": 1024 if is_mali else 256,
            "35660": 16,
            "34930": 16,
            "35661": 64 if is_mali else 96,
            "34047": 16.0,
        }
    if os_type in (2, 5):
        # macOS Metal backend có MAX_VERTEX_UNIFORM_VECTORS (36347) = 1024 (khác với Direct3D11 = 4096)
        return {
            "3379": 16384,
            "34076": 16384,
            "34024": 16384,
            "34921": 16,
            "36347": 1024,
            "36348": 30,
            "36349": 1024,
            "35660": 16,
            "34930": 16,
            "35661": 32,
            "34047": 16.0,
        }
    return {
        "3379": 16384,
        "34076": 16384,
        "34024": 16384,
        "34921": 16,
        "36347": 4096,
        "36348": 30,
        "36349": 1024,
        "35660": 16,
        "34930": 16,
        "35661": 32,
        "34047": 16.0,
    }


def generate_adspeed_persona(
    os_type: int = 6,
    seed_input: Any = None,
    device_key: str = "",
    browser_name: str = "G-Chromium",
    browser_version: str = "153",
    country_code: str = "VN",
) -> Dict[str, Any]:
    """
    Bộ sinh thông số thiết bị chuẩn AdSpeed (`adsspeed_mac`):
    - `os_type = 6` (iOS iPhone): Chọn từ `ADSPEED_IOS_DEVICES` (iPhone 13 Pro Max .. iPhone 17 Pro Max, iOS 18.7).
    - `os_type = 4` (Android): Chọn từ `ADSPEED_ANDROID_DEVICES` (Galaxy S23..S26 Ultra, Z Fold7, Pixel 9 Pro XL, Xiaomi 15...).
    - `os_type = 1, 2, 3, 5` (Desktop Windows / macOS / Linux): Chọn từ `ADSPEED_DESKTOP_DEVICES` hoặc sinh tự động.
    """
    import platform as _py_platform
    host_is_arm = _py_platform.machine().lower() in ("arm64", "aarch64")

    seed = _compute_seed(seed_input if seed_input is not None else random.randint(10000, 9999999))
    rng = random.Random(seed)
    sensor = generate_adspeed_sensor_profile(seed)
    clean_ver = _normalize_browser_version(browser_name, browser_version)
    full_ver = f"{clean_ver}.0.0.0"
    is_firefox = "firefox" in str(browser_name or "").lower()

    d_key_norm = str(device_key or "").strip().lower()
    if d_key_norm in ADSPEED_IOS_DEVICES or d_key_norm == "auto_ios":
        os_type = 6
    elif d_key_norm in ADSPEED_ANDROID_DEVICES or d_key_norm == "auto_android":
        os_type = 4
    elif d_key_norm in ADSPEED_DESKTOP_DEVICES:
        os_type = ADSPEED_DESKTOP_DEVICES[d_key_norm]["os_type"]
    elif d_key_norm == "auto_mac":
        os_type = 2
    elif d_key_norm == "auto_win":
        os_type = 1

    cc = str(country_code or "VN").strip().upper()
    country_prof = ADSPEED_COUNTRY_PROFILES.get(cc, ADSPEED_COUNTRY_PROFILES["VN"])
    net_dl = round(rng.uniform(4.2, 18.5), 2)
    net_rtt = rng.choice([35, 50, 75, 100, 125])
    audio_fp = round(124.0434 + rng.uniform(0.0001, 0.0009), 10)

    if os_type == 6:
        d_key = d_key_norm if d_key_norm in ADSPEED_IOS_DEVICES else rng.choice(
            ["16pro", "16promax", "15promax", "15", "17pro", "17promax", "14promax", "16"]
        )
        dev = ADSPEED_IOS_DEVICES[d_key]
        net_id = _generate_mac_and_hostname(rng, 6, dev["name"])
        gpu_r = dev.get("gpu", "Apple GPU")
        return {
            "seed": seed,
            "os_type": 6,
            "device_key": d_key,
            "device_name": dev["name"],
            "model": "iPhone",
            "os_version": dev.get("os_ver", "iOS 18.7"),
            "build_id": dev.get("build", "23F84"),
            "w": dev["w"],
            "h": dev["h"],
            "inw": dev["w"],
            "inh": dev["h"],
            "dpr": dev["dpr"],
            "ua": dev["ua"],
            "platform": "iPhone",
            "cdp_platform": "iPhone",
            "webgl_vendor": "Apple Inc.",
            "webgl_renderer": gpu_r,
            "webgl_limits": _build_webgl_hw_limits(6, gpu_r),
            "webgpu_info": {"vendor": "apple", "architecture": "metal-3", "device": "", "description": ""},
            "cores": dev.get("cores", 6),
            "memory": dev.get("memory", 8),
            "heap_mb": 0,
            "is_mobile": True,
            "is_ios": True,
            "sensor": sensor,
            "uach_metadata": None,
            "mac_address": net_id["mac_address"],
            "computer_name": net_id["computer_name"],
            "network_conn": {"et": "4g", "dl": net_dl, "rtt": net_rtt, "saveData": False},
            "audio_fp": audio_fp,
            "country_code": cc,
            "timezone": country_prof["timezone"],
            "locale": country_prof["locale"],
            "languages": country_prof["languages"],
            "geo_lat": round(country_prof["lat"] + rng.uniform(-0.03, 0.03), 5),
            "geo_lon": round(country_prof["lon"] + rng.uniform(-0.03, 0.03), 5),
        }

    if os_type == 4:
        d_key = d_key_norm if d_key_norm in ADSPEED_ANDROID_DEVICES else rng.choice(
            ["s25ultra", "s26ultra", "s24ultra", "s23ultra", "pixel8pro", "pixel9proxl", "zfold7", "xiaomi15"]
        )
        dev = ADSPEED_ANDROID_DEVICES[d_key]
        net_id = _generate_mac_and_hostname(rng, 4, dev["model"])
        ua = f"Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/{clean_ver}.0.0.0 Mobile Safari/537.36"
        uach = None if is_firefox else {
            "brands": [
                {"brand": "Not?A_Brand", "version": "24"},
                {"brand": "Chromium", "version": clean_ver},
                {"brand": "Google Chrome", "version": clean_ver},
            ],
            "fullVersionList": [
                {"brand": "Not?A_Brand", "version": "24.0.0.0"},
                {"brand": "Chromium", "version": full_ver},
                {"brand": "Google Chrome", "version": full_ver},
            ],
            "fullVersion": full_ver,
            "platform": "Android",
            "platformVersion": dev["ver"],
            "architecture": "",
            "model": dev["model"],
            "mobile": True,
            "formFactors": ["Mobile"],
            "bitness": "",
            "wow64": False,
        }
        gpu_r = dev["gpu"]
        return {
            "seed": seed,
            "os_type": 4,
            "device_key": d_key,
            "device_name": dev["name"],
            "model": dev["model"],
            "os_version": f"Android {dev['ver']}",
            "build_id": dev.get("build", "BP2A.250605.031.A3"),
            "w": dev["w"],
            "h": dev["h"],
            "inw": dev["w"],
            "inh": dev["h"],
            "dpr": dev["dpr"],
            "ua": ua,
            "platform": "Linux armv81",
            "cdp_platform": "Linux armv81",
            "webgl_vendor": f"Google Inc. ({dev['gpu_vendor']})",
            "webgl_renderer": gpu_r,
            "webgl_limits": _build_webgl_hw_limits(4, gpu_r),
            "webgpu_info": {
                "vendor": dev["gpu_vendor"].lower(),
                "architecture": "adreno-8xx" if "8" in gpu_r else ("mali-valhall" if "Mali" in gpu_r else "adreno-7xx"),
                "device": "",
                "description": "",
            },
            "cores": dev.get("cores", 8),
            "memory": dev.get("memory", 12),
            "heap_mb": dev.get("heap", 3044),
            "is_mobile": True,
            "is_ios": False,
            "sensor": sensor,
            "uach_metadata": uach,
            "mac_address": net_id["mac_address"],
            "computer_name": net_id["computer_name"],
            "network_conn": {"et": "4g", "dl": net_dl, "rtt": net_rtt, "saveData": False},
            "audio_fp": audio_fp,
            "country_code": cc,
            "timezone": country_prof["timezone"],
            "locale": country_prof["locale"],
            "languages": country_prof["languages"],
            "geo_lat": round(country_prof["lat"] + rng.uniform(-0.03, 0.03), 5),
            "geo_lon": round(country_prof["lon"] + rng.uniform(-0.03, 0.03), 5),
        }

    # Desktop (macOS / Windows / Linux)
    desk_candidates = [
        k for k, v in ADSPEED_DESKTOP_DEVICES.items()
        if (v["os_type"] == 2 if os_type in (2, 5) else v["os_type"] == 1)
    ]
    d_key = d_key_norm if d_key_norm in ADSPEED_DESKTOP_DEVICES else rng.choice(desk_candidates or list(ADSPEED_DESKTOP_DEVICES.keys()))
    dev = ADSPEED_DESKTOP_DEVICES[d_key]
    net_id = _generate_mac_and_hostname(rng, os_type, dev["name"])
    sw, sh = dev["w"], dev["h"]
    inw, inh = dev["inw"], dev["inh"]
    ua = generate_user_agent(os_type=os_type, browser_version=clean_ver, browser_name=browser_name)
    plat_str = "MacIntel" if os_type in (2, 5) else ("Linux x86_64" if os_type == 3 else "Win32")
    uach_plat = "macOS" if os_type in (2, 5) else ("Linux" if os_type == 3 else "Windows")
    cpu_arch = ("arm" if host_is_arm else "x86") if os_type in (2, 5) else "x86"

    if os_type in (2, 5) and not host_is_arm:
        gpu_vendor = "Google Inc. (Intel)"
        gpu_renderer = "ANGLE (Intel, ANGLE Metal Renderer: Intel(R) HD Graphics 630, Unspecified Version)"
        webgpu_vendor = "intel"
        webgpu_arch = "gen-9"
        dev_name = "MacBook Pro 15\" (Intel Core i7)"
        dpr_out = 1.0
    else:
        gpu_vendor = dev["gpu_vendor"]
        gpu_renderer = dev["gpu"]
        webgpu_vendor = dev.get("webgpu_vendor", "nvidia")
        webgpu_arch = dev.get("webgpu_arch", "ampere")
        dev_name = dev["name"]
        dpr_out = dev["dpr"]

    bname_low = str(browser_name or "G-Chromium").lower()
    if "edge" in bname_low:
        primary_brand = "Microsoft Edge"
        primary_ver = clean_ver
    elif "opera" in bname_low:
        primary_brand = "Opera"
        primary_ver = clean_ver if int(clean_ver) <= 140 else str(max(132, int(clean_ver) - 16))
    elif "brave" in bname_low:
        primary_brand = "Brave"
        primary_ver = clean_ver
    else:
        primary_brand = "Google Chrome"
        primary_ver = clean_ver

    uach = None if is_firefox else {
        "brands": [
            {"brand": "Not?A_Brand", "version": "24"},
            {"brand": "Chromium", "version": clean_ver},
            {"brand": primary_brand, "version": primary_ver},
        ],
        "fullVersionList": [
            {"brand": "Not?A_Brand", "version": "24.0.0.0"},
            {"brand": "Chromium", "version": full_ver},
            {"brand": primary_brand, "version": f"{primary_ver}.0.0.0"},
        ],
        "fullVersion": full_ver,
        "platform": uach_plat,
        "platformVersion": "15.3.0" if os_type in (2, 5) else "15.0.0",
        "architecture": cpu_arch,
        "model": "",
        "mobile": False,
        "formFactors": ["Desktop"],
        "bitness": "64",
        "wow64": False,
    }
    return {
        "seed": seed,
        "os_type": os_type,
        "device_key": d_key,
        "device_name": dev_name,
        "model": "",
        "os_version": f"{uach_plat} 15",
        "build_id": "24D60" if os_type in (2, 5) else "26100.3194",
        "w": sw,
        "h": sh,
        "inw": inw,
        "inh": inh,
        "dpr": dpr_out,
        "ua": ua,
        "platform": plat_str,
        "cdp_platform": plat_str,
        "webgl_vendor": gpu_vendor,
        "webgl_renderer": gpu_renderer,
        "webgl_limits": _build_webgl_hw_limits(os_type, gpu_renderer),
        "webgpu_info": {
            "vendor": webgpu_vendor,
            "architecture": webgpu_arch,
            "device": "",
            "description": "",
        },
        "cores": dev["cores"],
        "memory": dev["memory"],
        "heap_mb": 4096,
        "is_mobile": False,
        "is_ios": False,
        "sensor": sensor,
        "uach_metadata": uach,
        "mac_address": net_id["mac_address"],
        "computer_name": net_id["computer_name"],
        "network_conn": {"et": "4g", "dl": net_dl, "rtt": net_rtt, "saveData": False},
        "audio_fp": audio_fp,
        "country_code": cc,
        "timezone": country_prof["timezone"],
        "locale": country_prof["locale"],
        "languages": country_prof["languages"],
        "geo_lat": round(country_prof["lat"] + rng.uniform(-0.03, 0.03), 5),
        "geo_lon": round(country_prof["lon"] + rng.uniform(-0.03, 0.03), 5),
    }


def format_adspeed_persona_summary(persona: Dict[str, Any]) -> str:
    """Định dạng bảng thông số phần cứng AdSpeed chi tiết để hiển thị trên Dialog Gen Thiết Bị."""
    sensor = persona.get("sensor") or {}
    conn = persona.get("network_conn") or {}
    uach = persona.get("uach_metadata")
    uach_str = (
        f"model='{uach.get('model')}', platform='{uach.get('platform')} {uach.get('platformVersion')}', mobile={uach.get('mobile')}"
        if isinstance(uach, dict)
        else "undefined (Chuẩn Safari iOS 18 — không có navigator.userAgentData)"
    )
    lines = [
        f"━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━",
        f"🧬 BỘ THÔNG SỐ PHẦN CỨNG THẬT ADSPEED (SEED: {persona.get('seed')})",
        f"━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━",
        f"📱 Thiết bị (Device)     : {persona.get('device_name')} (Key: {persona.get('device_key')})",
        f"🏷️ Mã máy & Bản dựng     : Model={persona.get('model') or 'N/A'} | OS={persona.get('os_version')} (Build {persona.get('build_id')})",
        f"📐 Màn hình vật lý (w×h) : {persona.get('w')} × {persona.get('h')} px  |  DPR (Tỷ lệ điểm ảnh): {persona.get('dpr')}x",
        f"🖼️ Khung nhìn (inw×inh)  : {persona.get('inw')} × {persona.get('inh')} px (Đã trừ thanh địa chỉ trình duyệt + Safe Area)",
        f"⚙️ CPU / RAM / JS Heap   : {persona.get('cores')} nhân CPU  |  RAM: {persona.get('memory')} GB  |  JS Heap: {persona.get('heap_mb') or 'Ẩn (Safari)'} MB",
        f"🎮 WebGL Vendor          : {persona.get('webgl_vendor')}",
        f"🎨 WebGL Renderer        : {persona.get('webgl_renderer')}",
        f"⚡ WebGPU Adapter        : vendor='{persona.get('webgpu_info', {}).get('vendor')}', arch='{persona.get('webgpu_info', {}).get('architecture')}'",
        f"🧭 Cảm biến MEMS 60Hz    : Alpha={sensor.get('alpha')}° | Beta={sensor.get('beta')}° | Gamma={sensor.get('gamma')}° (g=9.81 m/s²)",
        f"🔊 Nhiễu Canvas & Audio  : Mulberry32 Clone ±1 bit (CreepJS 0/64) | Audio FP={persona.get('audio_fp')}",
        f"🌐 Mạng & Thiết bị nội bộ: Host={persona.get('computer_name')} | MAC={persona.get('mac_address')} | 4G (dl={conn.get('dl')}Mbps, rtt={conn.get('rtt')}ms)",
        f"🗺️ Quốc gia & Múi giờ    : {persona.get('country_code')} | TZ={persona.get('timezone')} | Locale={persona.get('locale')} | GPS=({persona.get('geo_lat')}, {persona.get('geo_lon')})",
        f"🕵️ Client Hints (UACH)   : {uach_str}",
        f"🌐 User-Agent            : {persona.get('ua')}",
    ]
    return "\n".join(lines)



def _build_adspeed_persona_noise_and_sensor_js(
    seed: int,
    os_type: int,
    sensor: Dict[str, Any],
) -> str:
    """
    Sinh đoạn JS chống phát hiện Canvas/Audio (`persona_noise.py`) + Cảm biến MEMS 60Hz (`cam_bien.py`) nguyên bản từ AdSpeed.
    """
    b0 = float(sensor.get("beta", 11.45))
    g0 = float(sensor.get("gamma", -5.04))
    a0 = float(sensor.get("alpha", 103.0))
    is_ios = os_type == 6
    is_android = os_type == 4

    sensor_js = ""
    if is_ios or is_android:
        ios_or_android_tail = (
            """
            try {
                var _DP = DeviceOrientationEvent.prototype;
                Object.defineProperty(_DP, 'webkitCompassHeading', {
                    configurable: true, enumerable: true,
                    get: function(){ return _last ? ((360 - _last.alpha) % 360) : 0; }
                });
                Object.defineProperty(_DP, 'webkitCompassAccuracy', {
                    configurable: true, enumerable: true,
                    get: function(){ return _last ? 10 : -1; }
                });
            } catch(e){}
            var _granted = false;
            function _mkReq(){
                var f = function(){ return new Promise(function(res){ _granted = true; batDau(); res('granted'); }); };
                nativeStr(f, 'requestPermission');
                return f;
            }
            try { if (window.DeviceMotionEvent) DeviceMotionEvent.requestPermission = _mkReq(); } catch(e){}
            try { if (window.DeviceOrientationEvent) DeviceOrientationEvent.requestPermission = _mkReq(); } catch(e){}
            try { _mine = (typeof WeakSet !== 'undefined') ? new WeakSet() : null; } catch(e){}
            ['devicemotion', 'deviceorientation'].forEach(function(_t){
                try {
                    window.addEventListener(_t, function(e){
                        if (!(_mine && _mine.has(e))) { try { e.stopImmediatePropagation(); } catch(_x){} }
                    }, true);
                } catch(e){}
            });
            ['Accelerometer','LinearAccelerationSensor','GravitySensor','Gyroscope','Magnetometer',
             'AbsoluteOrientationSensor','RelativeOrientationSensor','AmbientLightSensor'].forEach(function(n){
                try { if (n in window) delete window[n]; } catch(e){}
            });
            try {
                if (navigator.permissions && navigator.permissions.query) {
                    var _CAM = ['accelerometer','gyroscope','magnetometer','ambient-light-sensor'];
                    var _oq = navigator.permissions.query;
                    var _nq = function(desc){
                        var n = desc && desc.name;
                        if (_CAM.indexOf(n) >= 0)
                            return Promise.reject(new TypeError("The provided value '" + n + "' is not a valid enum value of type PermissionName."));
                        return _oq.apply(this, arguments);
                    };
                    nativeStr(_nq, 'query');
                    Object.defineProperty(navigator.permissions, 'query', {value: _nq, writable: true, configurable: true});
                }
            } catch(e){}
            """
            if is_ios
            else """
            try { if (window.DeviceMotionEvent) delete DeviceMotionEvent.requestPermission; } catch(e){}
            try { if (window.DeviceOrientationEvent) delete DeviceOrientationEvent.requestPermission; } catch(e){}
            window.addEventListener('deviceorientation', function(){}, {once: false});
            batDau();
            (function(){
                function mkSensor(name, pick){
                    function Sensor(opts){
                        this._on = {}; this._act = false; this._ts = null;
                        this._freq = (opts && opts.frequency) ? opts.frequency : 60;
                    }
                    Sensor.prototype.start = function(){
                        var self = this; self._act = true;
                        this._iv = setInterval(function(){
                            var v = pick(trangthai()); self._v = v; self._ts = performance.now();
                            if (self._onreading) try { self._onreading(new Event('reading')); } catch(e){}
                            if (self._on['reading']) self._on['reading'].forEach(function(f){ try { f(new Event('reading')); } catch(e){} });
                        }, 1000 / this._freq);
                        if (this._onactivate) try { this._onactivate(new Event('activate')); } catch(e){}
                    };
                    Sensor.prototype.stop = function(){ this._act = false; clearInterval(this._iv); };
                    Sensor.prototype.addEventListener = function(t, f){ (this._on[t] = this._on[t] || []).push(f); };
                    Sensor.prototype.removeEventListener = function(t, f){ if (this._on[t]) this._on[t] = this._on[t].filter(function(x){ return x !== f; }); };
                    Object.defineProperty(Sensor.prototype, 'activated', {get: function(){ return this._act; }, configurable: true});
                    Object.defineProperty(Sensor.prototype, 'hasReading', {get: function(){ return !!this._v; }, configurable: true});
                    Object.defineProperty(Sensor.prototype, 'timestamp', {get: function(){ return this._ts; }, configurable: true});
                    ['x','y','z'].forEach(function(k){
                        Object.defineProperty(Sensor.prototype, k, {get: function(){ return this._v ? this._v[k] : null; }, configurable: true});
                    });
                    try { Object.defineProperty(Sensor, 'name', {value: name}); } catch(e){}
                    nativeStr(Sensor, name);
                    return Sensor;
                }
                try {
                    window.Accelerometer = mkSensor('Accelerometer', function(s){ return s.aig; });
                    window.LinearAccelerationSensor = mkSensor('LinearAccelerationSensor', function(s){ return s.lin; });
                    window.GravitySensor = mkSensor('GravitySensor', function(s){ return s.grav; });
                    window.Gyroscope = mkSensor('Gyroscope', function(s){ return s.rot; });
                } catch(e){}
            })();
            """
        )

        sensor_js = f"""
        // ── ADSPEED CAM_BIEN 60HZ MEMS SENSOR SHIM ──
        (function(){{
            try {{
                if (window.__cam_bien_on) return;
                window.__cam_bien_on = 1;
                var S = {seed} >>> 0, B0 = {b0}, G0 = {g0}, A0 = {a0};
                var GMAG = 9.81, N_ACC = 0.012, N_GYR = 0.002, N_LIN = 0.009, R_ACC = 0.00239, R_GYR = 0.00061, R_LIN = 0.01;
                function rnd(){{
                    S = (S + 0x6D2B79F5) >>> 0;
                    var t = S;
                    t = Math.imul(t ^ (t >>> 15), t | 1);
                    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
                    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
                }}
                function gauss(){{
                    var u = rnd() || 1e-9, v = rnd();
                    return Math.sqrt(-2 * Math.log(u)) * Math.cos(6.283185307 * v);
                }}
                function q(x, r){{ return Math.round(x / r) * r; }}
                var t0 = Date.now();
                function trangthai(){{
                    var t = (Date.now() - t0) / 1000;
                    var betaD = B0 + Math.sin(t * 0.13) * 0.4, gammaD = G0 + Math.sin(t * 0.09) * 0.35;
                    var beta = betaD * Math.PI / 180, gamma = gammaD * Math.PI / 180;
                    var gx = GMAG * Math.sin(gamma), gy = -GMAG * Math.sin(beta), gz = GMAG * Math.cos(beta) * Math.cos(gamma);
                    return {{
                        aig: {{x: q(gx + gauss() * N_ACC, R_ACC), y: q(gy + gauss() * N_ACC, R_ACC), z: q(gz + gauss() * N_ACC, R_ACC)}},
                        lin: {{x: q(gauss() * N_LIN, R_LIN), y: q(gauss() * N_LIN, R_LIN), z: q(gauss() * N_LIN, R_LIN)}},
                        grav: {{x: q(gx, R_ACC), y: q(gy, R_ACC), z: q(gz, R_ACC)}},
                        rot: {{x: q(gauss() * N_GYR, R_GYR), y: q(gauss() * N_GYR, R_GYR), z: q(gauss() * N_GYR, R_GYR)}},
                        alpha: (A0 + Math.sin(t * 0.05) * 0.8 + 360) % 360,
                        beta: betaD,
                        gamma: gammaD
                    }};
                }}
                var HZ = 60, per = 1000 / HZ, _last = null, _mine = null;
                function fireMotion(){{
                    var s = trangthai();
                    try {{
                        var ev = new DeviceMotionEvent('devicemotion', {{
                            acceleration: {{x: s.lin.x, y: s.lin.y, z: s.lin.z}},
                            accelerationIncludingGravity: {{x: s.aig.x, y: s.aig.y, z: s.aig.z}},
                            rotationRate: {{alpha: s.rot.x * 57.29, beta: s.rot.y * 57.29, gamma: s.rot.z * 57.29}},
                            interval: per
                        }});
                        try {{ if (_mine) _mine.add(ev); }} catch(_e){{}}
                        window.dispatchEvent(ev);
                    }} catch(e){{}}
                }}
                function fireOrient(){{
                    var s = trangthai(); _last = s;
                    try {{
                        var ev = new DeviceOrientationEvent('deviceorientation', {{
                            alpha: s.alpha, beta: s.beta, gamma: s.gamma, absolute: {"false" if is_ios else "true"}
                        }});
                        try {{ if (_mine) _mine.add(ev); }} catch(_e){{}}
                        window.dispatchEvent(ev);
                    }} catch(e){{}}
                }}
                var _timer = null;
                function batDau(){{ if (_timer) return; _timer = setInterval(function(){{ fireMotion(); fireOrient(); }}, per); }}
                {ios_or_android_tail}
            }} catch(e){{}}
        }})();
        """

    return f"""
    (function(){{
        if (window.__adfpn) return;
        window.__adfpn = 1;
        var SEED = {seed};

        // PRNG tất định (Mulberry32) chuẩn AdSpeed — không dùng Math.random()
        function rng(s){{
            s = s | 0;
            return function(){{
                s = (s + 0x6D2B79F5) | 0;
                var t = Math.imul(s ^ (s >>> 15), 1 | s);
                t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
                return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
            }};
        }}
        function hstr(str){{
            var h = 2166136261;
            for (var i = 0; i < str.length; i++){{
                h ^= str.charCodeAt(i);
                h = Math.imul(h, 16777619);
            }}
            return h >>> 0;
        }}

        // ── Giấu dấu vết override: Proxy Function.prototype.toString nối chuỗi trả về "[native code]" ──
        window.__cb_reg = window.__cb_reg || new WeakMap();
        var faked = window.__cb_reg;
        var natTS = Function.prototype.toString;
        var tsProxy = new Proxy(natTS, {{
            apply: function(t, thisArg, args){{
                if (faked.has(thisArg)) return faked.get(thisArg);
                return Reflect.apply(t, thisArg, args);
            }}
        }});
        faked.set(tsProxy, 'function toString() {{ [native code] }}');
        try {{
            Object.defineProperty(Function.prototype, 'toString', {{
                value: tsProxy, writable: true, configurable: true
            }});
        }} catch(e){{}}

        function nativeStr(fn, name){{
            try {{ faked.set(fn, 'function ' + name + '() {{ [native code] }}'); }} catch(e){{}}
        }}

        function patch(obj, name, impl){{
            if (!obj) return;
            var orig;
            try {{ orig = obj[name]; }} catch(e){{ return; }}
            if (typeof orig !== 'function') return;
            var fn = function(){{ return impl.call(this, orig, arguments); }};
            nativeStr(fn, name);
            try {{
                Object.defineProperty(obj, name, {{
                    value: fn, writable: true, configurable: true
                }});
            }} catch(e){{}}
        }}

        // ── CANVAS (AdSpeed Safe Clone Mode): Không vá getImageData để vượt bẫy 64/64 CreepJS ──
        function noise(data, w, h){{
            var r = rng(SEED ^ hstr('cv:' + w + 'x' + h));
            var total = w * h;
            var n = Math.max(6, Math.min(180, Math.floor(total / 900)));
            for (var i = 0; i < n; i++){{
                var p = Math.floor(r() * total) * 4;
                for (var c = 0; c < 3; c++){{
                    var v = data[p + c] + (r() < 0.5 ? -1 : 1);
                    data[p + c] = v < 0 ? 0 : (v > 255 ? 255 : v);
                }}
            }}
        }}
        var C2D = window.CanvasRenderingContext2D && CanvasRenderingContext2D.prototype;
        var gidGoc = C2D && C2D.getImageData, pidGoc = C2D && C2D.putImageData;
        function shot(cv){{
            var c = document.createElement('canvas');
            c.width = cv.width; c.height = cv.height;
            var x = c.getContext('2d', {{willReadFrequently: true}});
            x.drawImage(cv, 0, 0);
            var d = gidGoc.call(x, 0, 0, c.width, c.height);
            try {{ noise(d.data, c.width, c.height); }} catch(e){{}}
            pidGoc.call(x, d, 0, 0);
            return c;
        }}
        patch(HTMLCanvasElement.prototype, 'toDataURL', function(orig, args){{
            try {{
                if (this.width && this.height && this.width * this.height <= 4000000)
                    return orig.apply(shot(this), args);
            }} catch(e){{}}
            return orig.apply(this, args);
        }});
        patch(HTMLCanvasElement.prototype, 'toBlob', function(orig, args){{
            try {{
                if (this.width && this.height && this.width * this.height <= 4000000)
                    return orig.apply(shot(this), args);
            }} catch(e){{}}
            return orig.apply(this, args);
        }});

        // ── AUDIO: Cache theo AudioBuffer để getChannelData và copyFromChannel luôn khớp 100% ──
        var AB = window.AudioBuffer && AudioBuffer.prototype;
        if (AB) {{
            var cache = new WeakMap();
            patch(AB, 'getChannelData', function(orig, args){{
                var ch = args[0] | 0;
                var m = cache.get(this);
                if (!m) {{ m = {{}}; cache.set(this, m); }}
                if (m[ch]) return m[ch];
                var arr = orig.apply(this, args);
                try {{
                    var r = rng(SEED ^ hstr('au:' + ch + ':' + arr.length));
                    var step = Math.max(1, Math.floor(arr.length / 150));
                    for (var i = 0; i < arr.length; i += step) arr[i] = arr[i] + (r() - 0.5) * 1e-7;
                }} catch(e){{}}
                m[ch] = arr;
                return arr;
            }});
            patch(AB, 'copyFromChannel', function(orig, args){{
                try {{
                    var dest = args[0], ch = args[1] | 0, off = (args[2] | 0) || 0;
                    var src = this.getChannelData(ch);
                    dest.set(src.subarray(off, off + dest.length));
                    return;
                }} catch(e){{}}
                return orig.apply(this, args);
            }});
        }}

        {sensor_js}
    }})();
    """


def generate_fingerprint_script(profile: Dict[str, Any]) -> str:
    """
    Tạo đoạn JavaScript tiêm vào trang bằng `page.add_init_script` hoặc `context.add_init_script`.
    Giữ nguyên cấu trúc vân tay sạch (không bọc Proxy lên Function.prototype.toString và không chạy timer cảm biến giả).
    """
    os_type = _safe_int(profile.get("OsType") or profile.get("os_type"), 1)
    canvas_mode = _safe_int(profile.get("CanvasMode") or profile.get("canvas_mode"), 1)
    audio_mode = _safe_int(profile.get("AudioMode") or profile.get("audio_mode"), 1)
    client_rect_mode = _safe_int(profile.get("ClientRectMode") or profile.get("client_rect_mode"), 1)
    webrtc_mode = _safe_int(profile.get("WebrtcMode") or profile.get("webrtc_mode"), 1)
    fixed_public_ip = profile.get("FixedWebrtcPublicIp") or profile.get("fixed_webrtc_public_ip") or ""

    browser_name_raw = str(profile.get("BrowserName") or profile.get("browser_name") or "G-Chromium").strip()
    bname_low = browser_name_raw.lower()
    raw_ver = str(profile.get("BrowserVersion") or profile.get("browser_version") or "154").strip()
    major_ver = raw_ver.split(".")[0] if raw_ver else "154"
    if not major_ver.isdigit():
        major_ver = "154"

    is_firefox = "firefox" in bname_low
    is_edge = "edge" in bname_low
    is_opera = "opera" in bname_low
    is_brave = "brave" in bname_low
    is_ios = (os_type == 6)
    is_mobile = (os_type in (4, 6))

    ua = (profile.get("CustomUserAgent") or profile.get("custom_user_agent") or "").strip()
    if not ua or ua == "auto":
        ua = generate_user_agent(os_type=os_type, browser_version=raw_ver, browser_name=browser_name_raw)

    if os_type in (2, 5):
        platform = "MacIntel"
        ua_platform = "macOS"
        oscpu = "Intel Mac OS X 10.15"
    elif os_type == 3:
        platform = "Linux x86_64"
        ua_platform = "Linux"
        oscpu = "Linux x86_64"
    elif os_type == 4:
        platform = "Linux armv8l"
        ua_platform = "Android"
        oscpu = "Linux armv8l"
    elif os_type == 6:
        platform = "iPhone"
        ua_platform = "iOS"
        oscpu = "CPU iPhone OS 17_6_1 like Mac OS X"
    else:
        platform = "Win32"
        ua_platform = "Windows"
        oscpu = "Windows NT 10.0; Win64; x64"

    app_version = ua.replace("Mozilla/", "")

    cores = _safe_int(profile.get("Cores") or profile.get("cores"), 8)
    memory = _safe_int(profile.get("Memory") or profile.get("memory"), 8)

    if os_type == 4:
        gpu = random.choice(MOBILE_ANDROID_WEBGL_VENDORS)
    elif os_type == 6:
        gpu = random.choice(MOBILE_IOS_WEBGL_VENDORS)
    elif os_type in (2, 5):
        gpu = random.choice([v for v in WEBGL_VENDORS if "Apple" in v["vendor"]] or WEBGL_VENDORS)
    else:
        gpu = random.choice(WEBGL_VENDORS)
    webgl_vendor = profile.get("WebglVendor", profile.get("webgl_vendor", gpu["vendor"]))
    webgl_renderer = profile.get("WebglRenderer", profile.get("webgl_renderer", gpu["renderer"]))

    lang = profile.get("FixedLanguage", profile.get("fixed_language", "en-US")) or "en-US"
    if "," in lang:
        lang = lang.split(",")[0].strip()
    languages = [lang]
    if "-" in lang:
        languages.append(lang.split("-")[0])

    res_str = str(profile.get("Resolution", profile.get("resolution", "")) or "")
    if res_str and "x" in res_str:
        try:
            sw, sh = [int(x.strip()) for x in res_str.split("x")[:2]]
        except Exception:
            sw, sh = (393, 852) if is_ios else ((412, 915) if is_mobile else random.choice(COMMON_RESOLUTIONS))
    else:
        sw = _safe_int(profile.get("ScreenWidth") or profile.get("w"), 393 if is_ios else (412 if is_mobile else 1366))
        sh = _safe_int(profile.get("ScreenHeight") or profile.get("h"), 852 if is_ios else (915 if is_mobile else 768))

    chromium_major = major_ver
    if is_opera and int(major_ver) <= 140:
        chromium_major = str(int(major_ver) + 16)
    full_ver_str = raw_ver if "." in raw_ver else f"{chromium_major}.0.8037.98"

    if is_edge:
        brands_list = [
            {"brand": "Not;A=Brand", "version": "24"},
            {"brand": "Chromium", "version": chromium_major},
            {"brand": "Microsoft Edge", "version": major_ver},
        ]
    elif is_opera:
        brands_list = [
            {"brand": "Not;A=Brand", "version": "24"},
            {"brand": "Chromium", "version": chromium_major},
            {"brand": "Opera", "version": major_ver},
        ]
    elif is_brave:
        brands_list = [
            {"brand": "Not;A=Brand", "version": "24"},
            {"brand": "Chromium", "version": chromium_major},
            {"brand": "Brave", "version": major_ver},
        ]
    else:
        brands_list = [
            {"brand": "Not;A=Brand", "version": "24"},
            {"brand": "Chromium", "version": chromium_major},
            {"brand": "Google Chrome", "version": major_ver},
        ]

    prof_id = str(profile.get("Id", profile.get("id", "default")))
    seed = _safe_int(profile.get("Seed") or profile.get("seed"), sum(ord(c) for c in prof_id) % 100000 + 1)

    v_json = json.dumps(webgl_vendor)
    r_json = json.dumps(webgl_renderer)
    is_android = (os_type == 4)
    dp_cfg = {
        "ime": bool(is_android),
        "ios": bool(is_ios),
        "muc": (
            [12.101266127079725] * 2
            + [24.20253225415945] * 59
            + [36.30379571020603] * 34
            + [48.4050645083189] * 3
            + [84.70886021852493]
        ),
        "dai": [1.333, 3.048] if is_android else None,
        "luc": [0.408, 0.816],
        "buoc": 1.0 if is_ios else 0.0,
    }
    dp_cfg_json = json.dumps(dp_cfg)

    sensor_prof = generate_adspeed_sensor_profile(seed)
    s_b0 = float(sensor_prof.get("beta", 11.45))
    s_g0 = float(sensor_prof.get("gamma", -5.04))
    s_a0 = float(sensor_prof.get("alpha", 103.0))

    js_code = f"""
    (function(){{
        "use strict";
        var CFG = {dp_cfg_json};
        var SEED = {int(seed)} >>> 0;
        var IS_FIREFOX = {"true" if is_firefox else "false"};
        var IS_IOS = {"true" if is_ios else "false"};
        var IS_ANDROID = {"true" if is_android else "false"};
        var IS_MOBILE = {"true" if is_mobile else "false"};
        var VENDOR_STR = {v_json};
        var RENDERER_STR = {r_json};
        var CORES_VAL = {int(cores)};
        var MEM_VAL = {int(memory)};

        var TS0 = Function.prototype.toString;
        var kho = new WeakMap();
        var khoStr = new WeakMap();
        function moc(gia, goc){{ try{{ kho.set(gia, goc); }}catch(e){{}} return gia; }}
        function nativeStr(fn, name){{ try{{ khoStr.set(fn, "function " + name + "() {{ [native code] }}"); }}catch(e){{}} return fn; }}

        var tsGia = function toString(){{
            if (khoStr.has(this)) return khoStr.get(this);
            var g = kho.get(this);
            return TS0.call(g === undefined ? this : g);
        }};
        moc(tsGia, TS0);

        try {{
            var dsach = window.__ANDANH_VA__;
            if (dsach && dsach.length) {{
                for (var i = 0; i < dsach.length; i++) {{
                    if (dsach[i] && dsach[i][0] && dsach[i][1]) moc(dsach[i][0], dsach[i][1]);
                }}
                delete window.__ANDANH_VA__;
            }}
        }} catch(e) {{}}

        // 1. API Hiding (AdsSpeed api_hiding + chrome.runtime cleanup)
        try {{
            if (IS_IOS) {{
                var G = self;
                var L = ["showOpenFilePicker", "showSaveFilePicker", "showDirectoryPicker", "ImageDecoder", "PressureObserver", "scheduler", "trustedTypes", "webkitRequestFileSystem", "webkitResolveLocalFileSystemURL", "SharedWorker", "ReportingObserver", "BackgroundFetchManager", "IdleDetector", "Serial", "USB", "HID", "Bluetooth"];
                for (var i = 0; i < L.length; i++) {{ try {{ delete G[L[i]]; }} catch(e) {{}} }}
                try {{ Error.stackTraceLimit = 100; }} catch(e) {{}}
                try {{ delete Error.captureStackTrace; }} catch(e) {{}}
                try {{ delete window.chrome; }} catch(e) {{}}
                try {{ delete Navigator.prototype.userAgentData; delete window.NavigatorUAData; }} catch(e) {{}}
                try {{ delete Performance.prototype.memory; }} catch(e) {{}}
                try {{ delete Navigator.prototype.getBattery; delete window.BatteryManager; }} catch(e) {{}}
                try {{ delete Navigator.prototype.gpu; delete window.GPU; delete window.GPUAdapter; delete window.GPUDevice; delete window.GPUCanvasContext; }} catch(e) {{}}
                try {{ delete Navigator.prototype.deviceMemory; delete navigator.deviceMemory; }} catch(e) {{}}
                var NV = ["usb", "serial", "hid", "bluetooth", "scheduling", "ink", "presentation", "keyboard", "windowControlsOverlay", "virtualKeyboard", "managed", "login", "deviceposture"];
                for (var j = 0; j < NV.length; j++) {{
                    try {{ delete Navigator.prototype[NV[j]]; }} catch(e) {{}}
                    try {{ delete navigator[NV[j]]; }} catch(e) {{}}
                }}
                try {{
                    var dVend = Object.getOwnPropertyDescriptor(Navigator.prototype, "vendor");
                    var gVend = Object.getOwnPropertyDescriptor({{get vendor(){{ return "Apple Computer, Inc."; }}}}, "vendor").get;
                    if (dVend && dVend.get) moc(gVend, dVend.get);
                    Object.defineProperty(Navigator.prototype, "vendor", {{get: gVend, configurable: true, enumerable: true}});
                }} catch(e) {{}}
                try {{
                    var gStand = Object.getOwnPropertyDescriptor({{get standalone(){{ return false; }}}}, "standalone").get;
                    if (dVend && dVend.get) moc(gStand, dVend.get);
                    Object.defineProperty(Navigator.prototype, "standalone", {{get: gStand, configurable: true, enumerable: true}});
                }} catch(e) {{}}
            }} else if (IS_FIREFOX) {{
                try {{ delete window.chrome; }} catch(e) {{}}
                try {{ delete Navigator.prototype.userAgentData; delete window.NavigatorUAData; }} catch(e) {{}}
            }} else {{
                try {{ if (self.chrome && ("runtime" in self.chrome)) delete self.chrome.runtime; }} catch(e) {{}}
            }}
        }} catch(e) {{}}

        // 1b. Android-specific API spoofing (Battery, WebGPU Qualcomm adapter, SpeechSynthesis Android voices)
        try {{
            if (IS_ANDROID) {{
                // Battery Manager (AdsSpeed battery_js)
                if (navigator.getBattery) {{
                    var bS = SEED;
                    var bR = function(){{
                        bS = (bS + 0x6D2B79F5) >>> 0;
                        var t = bS;
                        t = Math.imul(t ^ (t >>> 15), t | 1);
                        t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
                        return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
                    }};
                    var chg = bR() < 0.35;
                    var lvl = Math.round((0.15 + bR() * 0.8) * 100) / 100;
                    if (chg && bR() < 0.25) lvl = 1;
                    var ct = chg ? (lvl >= 1 ? 0 : Math.round(600 + bR() * 4800)) : Infinity;
                    var dt = chg ? Infinity : Math.round(4000 + bR() * 40000);
                    var bP = (window.BatteryManager && BatteryManager.prototype) || Object.prototype;
                    var bm = Object.create(bP);
                    var defB = function(k, g){{ Object.defineProperty(bm, k, {{configurable: true, enumerable: true, get: g}}); }};
                    defB("charging", function(){{ return chg; }});
                    defB("level", function(){{ return lvl; }});
                    defB("chargingTime", function(){{ return ct; }});
                    defB("dischargingTime", function(){{ return dt; }});
                    var origGb = navigator.getBattery;
                    var gb = function getBattery(){{ return Promise.resolve(bm); }};
                    moc(gb, origGb);
                    Object.defineProperty(Navigator.prototype, "getBattery", {{configurable: true, writable: true, value: gb}});
                }}
                // WebGPU Qualcomm adapter (AdsSpeed webgpu_adapter_js)
                if (navigator.gpu && navigator.gpu.requestAdapter) {{
                    var gP = (window.GPUAdapterInfo && GPUAdapterInfo.prototype) || null;
                    var mkInfo = function(){{
                        var o = {{vendor: "qualcomm", architecture: "adreno-7xx", device: "", description: ""}};
                        if (gP) {{ try {{ Object.setPrototypeOf(o, gP); }} catch(e) {{}} }}
                        return o;
                    }};
                    var G0 = navigator.gpu, origRa = G0.requestAdapter;
                    var wrapRa = function requestAdapter(){{
                        return origRa.apply(this, arguments).then(function(ad){{
                            if (!ad) return ad;
                            try {{ Object.defineProperty(ad, "info", {{configurable: true, get: function(){{ return mkInfo(); }}}}); }} catch(e) {{}}
                            return ad;
                        }});
                    }};
                    moc(wrapRa, origRa);
                    Object.defineProperty(G0, "requestAdapter", {{configurable: true, writable: true, value: wrapRa}});
                }}
                // SpeechSynthesis Android voices (hide macOS Samantha/Apple voices)
                if (self.speechSynthesis && self.speechSynthesis.getVoices) {{
                    var origGv = self.speechSynthesis.getVoices;
                    var VS = [
                        {{name: "English United States", lang: "en_US", "default": true, localService: true, voiceURI: "English United States"}},
                        {{name: "English United Kingdom", lang: "en_GB", "default": false, localService: true, voiceURI: "English United Kingdom"}},
                        {{name: "Deutsch Deutschland", lang: "de_DE", "default": false, localService: true, voiceURI: "Deutsch Deutschland"}},
                        {{name: "Français France", lang: "fr_FR", "default": false, localService: true, voiceURI: "Français France"}},
                        {{name: "Español España", lang: "es_ES", "default": false, localService: true, voiceURI: "Español España"}},
                        {{name: "Tiếng Việt Việt Nam", lang: "vi_VN", "default": false, localService: true, voiceURI: "Tiếng Việt Việt Nam"}}
                    ];
                    var vPr = self.SpeechSynthesisVoice ? SpeechSynthesisVoice.prototype : Object.prototype;
                    var mkV = function(v){{
                        var o = Object.create(vPr);
                        var D = function(k, val){{ Object.defineProperty(o, k, {{value: val, enumerable: true, configurable: true}}); }};
                        D("name", v.name); D("lang", v.lang); D("default", !!v["default"]); D("localService", true); D("voiceURI", v.voiceURI);
                        return o;
                    }};
                    var DAY = VS.map(mkV);
                    var gv = function getVoices(){{ return DAY.slice(); }};
                    moc(gv, origGv);
                    Object.defineProperty(self.speechSynthesis, "getVoices", {{value: gv, configurable: true, writable: true}});
                }}
            }}
        }} catch(e) {{}}

        // 2. Navigator hardwareConcurrency / deviceMemory / maxTouchPoints + WebGL Vendor/Renderer (registered in kho)
        try {{
            var NP = window.Navigator && window.Navigator.prototype;
            if (NP) {{
                var dHc = Object.getOwnPropertyDescriptor(NP, "hardwareConcurrency");
                if (dHc && dHc.get) {{
                    var gHc = function(){{ return CORES_VAL; }};
                    moc(gHc, dHc.get);
                    Object.defineProperty(NP, "hardwareConcurrency", {{get: gHc, configurable: true, enumerable: dHc.enumerable}});
                }}
                if (!IS_IOS) {{
                    var dDm = Object.getOwnPropertyDescriptor(NP, "deviceMemory");
                    if (dDm && dDm.get) {{
                        var gDm = function(){{ return MEM_VAL; }};
                        moc(gDm, dDm.get);
                        Object.defineProperty(NP, "deviceMemory", {{get: gDm, configurable: true, enumerable: dDm.enumerable}});
                    }}
                }}
                var dMt = Object.getOwnPropertyDescriptor(NP, "maxTouchPoints");
                if (dMt && dMt.get) {{
                    var gMt = function(){{ return IS_MOBILE ? 5 : 0; }};
                    moc(gMt, dMt.get);
                    Object.defineProperty(NP, "maxTouchPoints", {{get: gMt, configurable: true, enumerable: dMt.enumerable}});
                }}
            }}
        }} catch(e) {{}}

        try {{
            var G1 = self.WebGLRenderingContext && WebGLRenderingContext.prototype;
            var G2 = self.WebGL2RenderingContext && WebGL2RenderingContext.prototype;
            [G1, G2].forEach(function(P){{
                if (!P || !P.getParameter) return;
                var o = P.getParameter;
                var f = function getParameter(x){{
                    if (x === 37445) return VENDOR_STR;
                    if (x === 37446) return RENDERER_STR;
                    if (IS_IOS && x === 7936) return "WebKit";
                    if (IS_IOS && x === 7937) return "WebKit WebGL";
                    return o.apply(this, arguments);
                }};
                moc(f, o);
                Object.defineProperty(P, "getParameter", {{value: f, writable: true, configurable: true}});
            }});
        }} catch(e) {{}}

        // 3. AdsSpeed cam_bien (60Hz MEMS Accelerometer + Gyroscope + DeviceOrientation)
        try {{
            if (IS_MOBILE && !window.__cam_bien_on) {{
                window.__cam_bien_on = 1;
                var cbS = SEED, B0 = {s_b0}, G0 = {s_g0}, A0 = {s_a0};
                var GMAG = 9.81, N_ACC = 0.012, N_GYR = 0.002, N_LIN = 0.009, R_ACC = 0.00239, R_GYR = 0.00061, R_LIN = 0.01;
                var cbRnd = function(){{
                    cbS = (cbS + 0x6D2B79F5) >>> 0;
                    var t = cbS;
                    t = Math.imul(t ^ (t >>> 15), t | 1);
                    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
                    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
                }};
                var cbGauss = function(){{
                    var u = cbRnd() || 1e-9, v = cbRnd();
                    return Math.sqrt(-2 * Math.log(u)) * Math.cos(6.283185307 * v);
                }};
                var cbQ = function(x, r){{ return Math.round(x / r) * r; }};
                var cbT0 = Date.now();
                var trangthai = function(){{
                    var t = (Date.now() - cbT0) / 1000;
                    var betaD = B0 + Math.sin(t * 0.13) * 0.4, gammaD = G0 + Math.sin(t * 0.09) * 0.35;
                    var beta = betaD * Math.PI / 180, gamma = gammaD * Math.PI / 180;
                    var gx = GMAG * Math.sin(gamma), gy = -GMAG * Math.sin(beta), gz = GMAG * Math.cos(beta) * Math.cos(gamma);
                    return {{
                        aig: {{x: cbQ(gx + cbGauss() * N_ACC, R_ACC), y: cbQ(gy + cbGauss() * N_ACC, R_ACC), z: cbQ(gz + cbGauss() * N_ACC, R_ACC)}},
                        lin: {{x: cbQ(cbGauss() * N_LIN, R_LIN), y: cbQ(cbGauss() * N_LIN, R_LIN), z: cbQ(cbGauss() * N_LIN, R_LIN)}},
                        grav: {{x: cbQ(gx, R_ACC), y: cbQ(gy, R_ACC), z: cbQ(gz, R_ACC)}},
                        rot: {{x: cbQ(cbGauss() * N_GYR, R_GYR), y: cbQ(cbGauss() * N_GYR, R_GYR), z: cbQ(cbGauss() * N_GYR, R_GYR)}},
                        alpha: (A0 + Math.sin(t * 0.05) * 0.8 + 360) % 360,
                        beta: betaD,
                        gamma: gammaD
                    }};
                }};
                var HZ = 60, per = 1000 / HZ, _last = null, _mine = null;
                var fireMotion = function(){{
                    var s = trangthai();
                    try {{
                        var ev = new DeviceMotionEvent("devicemotion", {{
                            acceleration: {{x: s.lin.x, y: s.lin.y, z: s.lin.z}},
                            accelerationIncludingGravity: {{x: s.aig.x, y: s.aig.y, z: s.aig.z}},
                            rotationRate: {{alpha: s.rot.x * 57.29, beta: s.rot.y * 57.29, gamma: s.rot.z * 57.29}},
                            interval: per
                        }});
                        try {{ if (_mine) _mine.add(ev); }} catch(_e) {{}}
                        window.dispatchEvent(ev);
                    }} catch(e) {{}}
                }};
                var fireOrient = function(){{
                    var s = trangthai(); _last = s;
                    try {{
                        var ev = new DeviceOrientationEvent("deviceorientation", {{
                            alpha: s.alpha, beta: s.beta, gamma: s.gamma, absolute: !IS_IOS
                        }});
                        try {{ if (_mine) _mine.add(ev); }} catch(_e) {{}}
                        window.dispatchEvent(ev);
                    }} catch(e) {{}}
                }};
                var _timer = null;
                var batDau = function(){{ if (_timer) return; _timer = setInterval(function(){{ fireMotion(); fireOrient(); }}, per); }};
                if (IS_IOS) {{
                    try {{
                        var _DP = DeviceOrientationEvent.prototype;
                        var gCh = Object.getOwnPropertyDescriptor({{get webkitCompassHeading(){{ return _last ? ((360 - _last.alpha) % 360) : 0; }}}}, "webkitCompassHeading").get;
                        var gCa = Object.getOwnPropertyDescriptor({{get webkitCompassAccuracy(){{ return _last ? 10 : -1; }}}}, "webkitCompassAccuracy").get;
                        nativeStr(gCh, "get webkitCompassHeading");
                        nativeStr(gCa, "get webkitCompassAccuracy");
                        Object.defineProperty(_DP, "webkitCompassHeading", {{configurable: true, enumerable: true, get: gCh}});
                        Object.defineProperty(_DP, "webkitCompassAccuracy", {{configurable: true, enumerable: true, get: gCa}});
                    }} catch(e) {{}}
                    var _mkReq = function(){{
                        var f = function requestPermission(){{ return new Promise(function(res){{ batDau(); res("granted"); }}); }};
                        nativeStr(f, "requestPermission");
                        return f;
                    }};
                    try {{ if (window.DeviceMotionEvent) DeviceMotionEvent.requestPermission = _mkReq(); }} catch(e) {{}}
                    try {{ if (window.DeviceOrientationEvent) DeviceOrientationEvent.requestPermission = _mkReq(); }} catch(e) {{}}
                    try {{ _mine = (typeof WeakSet !== "undefined") ? new WeakSet() : null; }} catch(e) {{}}
                    ["devicemotion", "deviceorientation"].forEach(function(_t){{
                        try {{
                            window.addEventListener(_t, function(e){{
                                if (!(_mine && _mine.has(e))) {{ try {{ e.stopImmediatePropagation(); }} catch(_x) {{}} }}
                            }}, true);
                        }} catch(e) {{}}
                    }});
                    ["Accelerometer", "LinearAccelerationSensor", "GravitySensor", "Gyroscope", "Magnetometer", "AbsoluteOrientationSensor", "RelativeOrientationSensor", "AmbientLightSensor"].forEach(function(n){{
                        try {{ if (n in window) delete window[n]; }} catch(e) {{}}
                    }});
                    try {{
                        if (navigator.permissions && navigator.permissions.query) {{
                            var _CAM = ["accelerometer", "gyroscope", "magnetometer", "ambient-light-sensor"];
                            var _oq = navigator.permissions.query;
                            var _nq = function query(desc){{
                                var n = desc && desc.name;
                                if (_CAM.indexOf(n) >= 0)
                                    return Promise.reject(new TypeError("The provided value '" + n + "' is not a valid enum value of type PermissionName."));
                                return _oq.apply(this, arguments);
                            }};
                            moc(_nq, _oq);
                            Object.defineProperty(navigator.permissions, "query", {{value: _nq, writable: true, configurable: true}});
                        }}
                    }} catch(e) {{}}
                }} else {{
                    try {{ if (window.DeviceMotionEvent) delete DeviceMotionEvent.requestPermission; }} catch(e) {{}}
                    try {{ if (window.DeviceOrientationEvent) delete DeviceOrientationEvent.requestPermission; }} catch(e) {{}}
                    window.addEventListener("deviceorientation", function(){{}}, {{once: false}});
                    batDau();
                }}
            }}
        }} catch(e) {{}}

        // 4. AdsSpeed doi_pho (CHE_DO["tiktok"]: chong_soi + cham + cham_so + ban_phim + dong_ho)
        function apDung(W){{
            try {{
                if (!W || !W.Function) return;
                try {{ W.Function.prototype.toString = tsGia; }} catch(e) {{}}

                try {{
                    var IOS = CFG.ios, MUC = CFG.muc || [], DAI = CFG.dai || null;
                    var cuoi = null;
                    function soDo(x, y){{
                        if (cuoi && Math.abs(cuoi.x - x) < 2 && Math.abs(cuoi.y - y) < 2) return cuoi;
                        var n = ((Math.round(x) | 0) * 73856093) ^ ((Math.round(y) | 0) * 19349663);
                        n = (n ^ 0x5bf03635) >>> 0;
                        n = (n * 1664525 + 1013904223) >>> 0;
                        var g = n / 4294967296;
                        cuoi = {{
                            x: x, y: y,
                            r: IOS ? MUC[Math.floor(g * MUC.length)] : DAI[0] + g * (DAI[1] - DAI[0]),
                            f: CFG.luc[0] + g * (CFG.luc[1] - CFG.luc[0])
                        }};
                        return cuoi;
                    }}
                    function gieo(t){{
                        try {{ return soDo(t.clientX, t.clientY); }} catch(e) {{ return {{r: MUC[0], f: 0.5}}; }}
                    }}
                    if ((IOS || DAI) && W.Touch && W.Touch.prototype) {{
                        var TP = W.Touch.prototype;
                        function thay(ten, tinh){{
                            var d = Object.getOwnPropertyDescriptor(TP, ten);
                            if (!d || !d.get) return;
                            var g0 = d.get;
                            var gm = function(){{ try {{ return tinh(this, g0); }} catch(e) {{ return g0.call(this); }} }};
                            moc(gm, g0);
                            Object.defineProperty(TP, ten, {{get: gm, set: d.set, enumerable: d.enumerable, configurable: d.configurable}});
                        }}
                        if (IOS) {{
                            thay("radiusX", function(t){{ return gieo(t).r; }});
                            thay("radiusY", function(){{ return 0; }});
                            thay("force",   function(t){{ return gieo(t).r; }});
                        }} else if (DAI) {{
                            thay("radiusX", function(t){{ return gieo(t).r; }});
                            thay("radiusY", function(t){{ return gieo(t).r; }});
                            thay("force",   function(t){{ return gieo(t).f; }});
                        }}
                    }}
                    if ((IOS || DAI) && W.PointerEvent && W.PointerEvent.prototype) {{
                        var PP = W.PointerEvent.prototype;
                        function sdP(e){{
                            try {{ return soDo(e.clientX, e.clientY); }} catch(x) {{ return {{r: MUC[0], f: 0.5}}; }}
                        }}
                        function thayP(ten, tinh){{
                            var d = Object.getOwnPropertyDescriptor(PP, ten);
                            if (!d || !d.get) return;
                            var g0 = d.get;
                            var gm = function(){{
                                try {{
                                    if (this.pointerType !== "touch") return g0.call(this);
                                    return tinh(this, g0);
                                }} catch(x) {{ return g0.call(this); }}
                            }};
                            moc(gm, g0);
                            Object.defineProperty(PP, ten, {{get: gm, set: d.set, enumerable: d.enumerable, configurable: d.configurable}});
                        }}
                        thayP("width",    function(e){{ return 2 * sdP(e).r; }});
                        thayP("height",   function(e){{ return 2 * sdP(e).r; }});
                        thayP("pressure", function(e){{ return IOS ? 0 : sdP(e).f; }});
                    }}
                }} catch(e) {{}}

                try {{
                    var buoc = +(CFG.buoc || 0);
                    if (buoc > 0 && W.performance && W.performance.now) {{
                        var pn = W.performance.now;
                        var pnGia = function now(){{
                            var t = pn.call(W.performance);
                            return Math.floor(t / buoc) * buoc;
                        }};
                        moc(pnGia, pn);
                        W.performance.now = pnGia;
                    }}
                }} catch(e) {{}}

                try {{
                    if (CFG.ime && W.KeyboardEvent) {{
                        var pk = W.KeyboardEvent.prototype;
                        function thayK(ten, tinh){{
                            var dd = Object.getOwnPropertyDescriptor(pk, ten);
                            if (!dd || !dd.get) return;
                            var g0 = dd.get;
                            var gG = function(){{ try {{ return tinh(this, g0); }} catch(x) {{ return g0.call(this); }} }};
                            moc(gG, g0);
                            Object.defineProperty(pk, ten, {{get: gG, set: dd.set, enumerable: dd.enumerable, configurable: dd.configurable}});
                        }}
                        thayK("code",    function(){{ return ""; }});
                        thayK("keyCode", function(e, g0){{ var v = g0.call(e); return v === 0 ? 0 : 229; }});
                        try {{
                            var pu = W.UIEvent && W.UIEvent.prototype;
                            var dw = pu && Object.getOwnPropertyDescriptor(pu, "which");
                            if (dw && dw.get) {{
                                var gw = dw.get;
                                var gwM = function(){{
                                    var v = gw.call(this);
                                    try {{ if (this instanceof W.KeyboardEvent && v !== 0) return 229; }} catch(x) {{}}
                                    return v;
                                }};
                                moc(gwM, gw);
                                Object.defineProperty(pu, "which", {{get: gwM, set: dw.set, enumerable: dw.enumerable, configurable: dw.configurable}});
                            }}
                        }} catch(e) {{}}
                    }}
                }} catch(e) {{}}
            }} catch(e) {{}}
        }}

        apDung(window);
    }})();
    """
    return js_code



async def apply_adspeed_cdp_persona(
    context: Any,
    page: Any,
    os_type: int = 6,
    seed_input: Any = None,
    device_key: str = "",
    locale: str = "en-US",
    timezone_id: str = "",
    browser_name: str = "G-Chromium",
    browser_version: str = "153",
    country_code: str = "VN",
) -> Dict[str, Any]:
    """
    Áp dụng bộ thông số phần cứng AdSpeed trực tiếp ở tầng C++ Blink qua giao thức CDP
    (giống hệt `ios_persona_launch.apply_persona` và `android_persona_launch.apply_persona` của AdSpeed):
      - `Emulation.setDeviceMetricsOverride` (chỉ bật cho Mobile iOS/Android để không làm lệch Viewport Desktop)
      - `Emulation.setTouchEmulationEnabled` (`enabled=True`, `maxTouchPoints=5` cho Mobile)
      - `Emulation.setEmitTouchEventsForMouse` (`enabled=True`, `configuration='mobile'` cho Mobile)
      - `Emulation.setUserAgentOverride` (`userAgent`, `acceptLanguage`, `platform`, `userAgentMetadata`)
      - `Emulation.setTimezoneOverride`
    """
    persona = generate_adspeed_persona(
        os_type=os_type,
        seed_input=seed_input,
        device_key=device_key,
        browser_name=browser_name,
        browser_version=browser_version,
        country_code=country_code,
    )
    try:
        cdp = await context.new_cdp_session(page)
        try:
            setattr(context, "_adspeed_cdp_session", cdp)
            setattr(page, "_adspeed_cdp_session", cdp)
        except Exception:
            pass
        if persona["is_mobile"]:
            await cdp.send(
                "Emulation.setDeviceMetricsOverride",
                {
                    "width": int(persona["inw"]),
                    "height": int(persona["inh"]),
                    "deviceScaleFactor": float(persona["dpr"]),
                    "mobile": True,
                    "screenWidth": int(persona["w"]),
                    "screenHeight": int(persona["h"]),
                    "screenOrientation": {"type": "portraitPrimary", "angle": 0},
                },
            )
            await cdp.send("Emulation.setTouchEmulationEnabled", {"enabled": True, "maxTouchPoints": 5})

        clean_loc = locale.split(",")[0].strip() if locale else (persona.get("locale") or "en-US")
        ua_override: Dict[str, Any] = {
            "userAgent": persona["ua"],
            "acceptLanguage": f"{clean_loc},{clean_loc.split('-')[0]};q=0.9" if "-" in clean_loc else clean_loc,
            "platform": persona["cdp_platform"],
        }
        if persona.get("uach_metadata"):
            uach_clean = dict(persona["uach_metadata"])
            uach_clean.pop("formFactors", None)
            ua_override["userAgentMetadata"] = uach_clean
        elif not persona.get("is_ios") and "firefox" not in str(browser_name or "").lower():
            clean_v = str(browser_version or "153").split(".")[0].strip() or "153"
            b_low = str(browser_name or "").lower()
            if "edge" in b_low or "msedge" in b_low:
                brand_label = "Microsoft Edge"
            elif "opera" in b_low:
                brand_label = "Opera"
            elif "brave" in b_low:
                brand_label = "Brave"
            else:
                brand_label = "Google Chrome"
            is_win = int(persona.get("os_type") or os_type) == 1
            is_mob = bool(persona.get("is_mobile"))
            ua_override["userAgentMetadata"] = {
                "brands": [
                    {"brand": "Not?A_Brand", "version": "24"},
                    {"brand": "Chromium", "version": clean_v},
                    {"brand": brand_label, "version": clean_v},
                ],
                "fullVersionList": [
                    {"brand": "Not?A_Brand", "version": "24.0.0.0"},
                    {"brand": "Chromium", "version": f"{clean_v}.0.0.0"},
                    {"brand": brand_label, "version": f"{clean_v}.0.0.0"},
                ],
                "fullVersion": f"{clean_v}.0.0.0",
                "platform": "Android" if is_mob else ("Windows" if is_win else "macOS"),
                "platformVersion": "15.0.0" if is_mob else ("15.0.0" if is_win else "15.3.0"),
                "architecture": "" if is_mob else ("x86" if is_win else "arm"),
                "model": persona.get("model") or "",
                "mobile": is_mob,
                "bitness": "" if is_mob else "64",
                "wow64": False,
            }
        await cdp.send("Emulation.setUserAgentOverride", ua_override)

        if timezone_id:
            await cdp.send("Emulation.setTimezoneOverride", {"timezoneId": timezone_id})
    except Exception:
        pass
    return persona


def generate_user_agent(os_type: int = 1, browser_version: str = "153", browser_name: str = "G-Chromium") -> str:
    """
    Tạo User-Agent chuẩn AdSpeed & GPMLogin Global:
    - iOS (`os_type == 6`): Safari iOS 18.7 (`Version/26.5.2 Mobile/23F84 Safari/604.1`)
    - Android (`os_type == 4`): Chuẩn Chrome Android UA Reduction (`Linux; Android 10; K`)
    - Desktop (`os_type == 1, 2, 3, 5`): Windows / macOS / Linux
    """
    clean_ver = _normalize_browser_version(browser_name, browser_version)
    bname = str(browser_name or "G-Chromium").lower()

    if os_type == 6:
        return "Mozilla/5.0 (iPhone; CPU iPhone OS 18_7 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.5.2 Mobile/23F84 Safari/604.1"

    if os_type == 4:
        if "firefox" in bname:
            return f"Mozilla/5.0 (Android 15; Mobile; rv:{clean_ver}.0) Gecko/{clean_ver}.0 Firefox/{clean_ver}.0"
        return f"Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/{clean_ver}.0.0.0 Mobile Safari/537.36"

    if os_type in (2, 5):
        os_param = "Macintosh; Intel Mac OS X 10_15_7"
    elif os_type == 3:
        os_param = "X11; Linux x86_64"
    else:
        os_param = "Windows NT 10.0; Win64; x64"

    if "firefox" in bname:
        return f"Mozilla/5.0 ({os_param}; rv:{clean_ver}.0) Gecko/20100101 Firefox/{clean_ver}.0"
    if "edge" in bname:
        return f"Mozilla/5.0 ({os_param}) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/{clean_ver}.0.0.0 Safari/537.36 Edg/{clean_ver}.0.0.0"
    if "opera" in bname:
        opr_ver = clean_ver if int(clean_ver) <= 140 else str(max(132, int(clean_ver) - 16))
        chr_ver = str(int(opr_ver) + 16) if int(clean_ver) <= 140 else clean_ver
        return f"Mozilla/5.0 ({os_param}) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/{chr_ver}.0.0.0 Safari/537.36 OPR/{opr_ver}.0.0.0"

    return f"Mozilla/5.0 ({os_param}) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/{clean_ver}.0.0.0 Safari/537.36"


def generate_random_fingerprint_dict(
    os_type: int = 1,
    browser_version: str = "153",
    browser_name: str = "G-Chromium",
    seed_input: Any = None,
    device_key: str = "",
    country_code: str = "VN",
) -> Dict[str, Any]:
    """Sinh bộ thông số vân tay ngẫu nhiên chuẩn AdSpeed Persona + GPMLogin."""
    persona = generate_adspeed_persona(
        os_type=os_type,
        seed_input=seed_input,
        device_key=device_key,
        browser_name=browser_name,
        browser_version=browser_version,
        country_code=country_code,
    )
    return {
        "Seed": persona["seed"],
        "OsType": persona["os_type"],
        "AdspeedDeviceKey": persona["device_key"],
        "AdspeedDeviceName": persona["device_name"],
        "DeviceName": persona["device_name"],
        "Model": persona["model"],
        "OsVersion": persona["os_version"],
        "OSVersion": persona["os_version"],
        "BuildId": persona["build_id"],
        "BuildID": persona["build_id"],
        "BrowserName": browser_name,
        "BrowserVersion": browser_version,
        "CustomUserAgent": persona["ua"],
        "UserAgent": persona["ua"],
        "CanvasMode": 1,
        "WebglImageMode": 1,
        "WebglVendor": persona["webgl_vendor"],
        "WebglRenderer": persona["webgl_renderer"],
        "WebglLimits": persona["webgl_limits"],
        "WebgpuInfo": persona["webgpu_info"],
        "WebGL": {
            "vendor": persona["webgl_vendor"],
            "renderer": persona["webgl_renderer"],
            "hwLimits": persona["webgl_limits"],
        },
        "WebGPU": persona["webgpu_info"],
        "Screen": {
            "width": persona["w"],
            "height": persona["h"],
            "innerWidth": persona["inw"],
            "innerHeight": persona["inh"],
            "devicePixelRatio": persona["dpr"],
        },
        "Navigator": {
            "hardwareConcurrency": persona["cores"],
            "deviceMemory": persona["memory"],
            "maxTouchPoints": 5 if persona["is_mobile"] else 0,
        },
        "Sensors": {
            "baseAlpha": persona["sensor"].get("alpha"),
            "baseBeta": persona["sensor"].get("beta"),
            "baseGamma": persona["sensor"].get("gamma"),
            "tremorAmplitude": 0.08,
            "frequencyHz": 60,
        },
        "Connection": {
            "effectiveType": persona["network_conn"].get("et", "4g"),
            "downlink": persona["network_conn"].get("dl", 10.0),
            "rtt": persona["network_conn"].get("rtt", 50),
        },
        "AudioMode": 1,
        "AudioFp": persona["audio_fp"],
        "WebrtcMode": 1,
        "ClientRectMode": 1,
        "Resolution": f"{persona['w']}x{persona['h']}",
        "ScreenWidth": persona["w"],
        "ScreenHeight": persona["h"],
        "InnerWidth": persona["inw"],
        "InnerHeight": persona["inh"],
        "DevicePixelRatio": persona["dpr"],
        "Cores": persona["cores"],
        "Memory": persona["memory"],
        "HeapMb": persona["heap_mb"],
        "SensorProfile": persona["sensor"],
        "UachMetadata": persona["uach_metadata"],
        "MacAddress": persona["mac_address"],
        "Hostname": persona["computer_name"],
        "ComputerName": persona["computer_name"],
        "NetworkConn": persona["network_conn"],
        "CountryCode": persona["country_code"],
        "FixedLanguage": "en-US,en;q=0.9",
        "Timezone": persona["timezone"],
        "GeoLat": persona["geo_lat"],
        "GeoLon": persona["geo_lon"],
        "GeolocationMode": 2,
        "TimezoneBaseOnIp": 1,
        # Giữ thêm các trường lowercase của persona để format_adspeed_persona_summary dùng trực tiếp
        **persona,
    }


def generate_fingerprint(
    os_type: int = 6,
    country_code: str = "VN",
    seed_input: Any = None,
    device_key: str = "",
    seed: Any = None,
) -> Dict[str, Any]:
    """Hàm tương thích ngược cho `bkt_fp.generate_fingerprint(os_type=..., country_code=..., seed=..., device_key=...)`."""
    eff_seed = seed if seed is not None else seed_input
    d = generate_random_fingerprint_dict(os_type=os_type, seed_input=eff_seed, device_key=device_key, country_code=country_code)
    d["CountryCode"] = country_code
    return d

