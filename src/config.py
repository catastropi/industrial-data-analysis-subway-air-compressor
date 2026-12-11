"""센서 목록, 고장 보고서 구간, 피처 이름 등 여러 파일에서 같이 쓰는 상수."""

SEED = 0

ANALOG = ["TP2", "TP3", "H1", "DV_pressure", "Reservoirs", "Oil_temperature", "Motor_current"]
DIGITAL = ["COMP", "DV_eletric", "Towers", "MPG", "LPS", "Pressure_switch", "Oil_level", "Caudal_impulses"]
RAW = ANALOG + DIGITAL

# 데이터 제공처(UCI)의 고장 보고서 4건. 모두 Air leak.
# 보고 시각이 실제 누출 시작과 정확히 같다는 보장이 없어서 '근사 구간'으로 다룬다.
FAILURES = [
    ("2020-04-18 00:00", "2020-04-18 23:59"),
    ("2020-05-29 23:30", "2020-05-30 06:00"),
    ("2020-06-05 10:00", "2020-06-07 14:30"),
    ("2020-07-15 14:30", "2020-07-15 19:00"),
]

# 이 시간(초) 이상 기록이 끊기면 새 구간(segment)으로 본다
GAP_SEC = 60

# 압축기 운전 특징 12개 (1시간 윈도우마다 계산)
CYCLE = ["load_ratio", "offload_ratio", "off_ratio", "starts_per_h", "load_len_mean", "load_len_max",
         "tp3_rate_off", "tp3_rate_offload", "tp3_rate_load", "tp3_range", "oil_on_mean", "motor_load_mean"]
# 센서값의 평균·표준편차 28개 (Reservoirs는 TP3와 거의 같은 신호라 뺐다)
RAWF = [f"{c}_{s}" for c in RAW if c != "Reservoirs" for s in ("mean", "std")]
# 운전 특징에서 온도·전류 수준값 2개를 뺀 10개 (발표의 '운전 흐름 10개')
CYCLE_S = [c for c in CYCLE if c not in ("oil_on_mean", "motor_load_mean")]

# 윈도우 표에서 float32로 계산되는 열. CSV로 저장했다가 읽을 때 float32로 되돌려야
# 메모리에서 계산한 것과 같은 값이 된다(공선성이 큰 LR RAW는 이 정도 차이에도 AP가 달라진다).
F32_COLS = [f"{c}_{s}" for c in ANALOG for s in ("mean", "std")] + \
           ["load_ratio", "offload_ratio", "off_ratio", "tp3_range", "oil_on_mean", "motor_load_mean"]
