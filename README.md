# 산업데이터분석: 지하철 공기압축기 공기 누출 탐지

산업데이터분석 수업 팀 프로젝트(13조, 4명)입니다. 포르투갈 포르투 지하철 압축기의 센서 기록(MetroPT-3)으로 공기 누출을 찾는 문제를 다뤘습니다. 점수를 높이는 것보다 **학습 기간이나 입력 표현을 바꿔도 결과가 유지되는지**를 확인하는 쪽에 시간을 썼습니다.

- 발표 자료: [`docs/team13_presentation.pdf`](docs/team13_presentation.pdf)
- 분석 노트북: [`notebooks/MetroPT3_analysis.ipynb`](notebooks/MetroPT3_analysis.ipynb) (셀마다 해설이 붙어 있고 실행 결과가 저장되어 있습니다)

## 문제와 데이터

- 데이터: [MetroPT-3](https://archive.ics.uci.edu/dataset/791/metropt+3+dataset), 2020년 2~8월, 1,516,948행, 센서 15개(연속형 7개, 디지털 8개)
- 설명서에는 1Hz로 적혀 있지만 실제 timestamp는 10초 간격입니다.
- 정비 보고서에 고장이 4건 있고 모두 공기 누출입니다. 전체 행의 약 2%입니다.
- 10초 행을 1시간 윈도우로 요약하고, 각 윈도우가 고장 구간에 속하는지 맞히는 이진 분류로 풀었습니다. 윈도우 4,048개 중 양성은 82개입니다.
- 평가는 월 단위 Rolling Origin입니다. 과거 달로 학습하고 다음 달을 평가합니다. 5·6·7월이 평가 달이고(E2, E3, E4), E1은 학습에만 씁니다. 8월에는 고장이 없습니다.
- 주 지표는 AUC와 AP입니다.

## 진행 과정

| 단계 | 한 일 | 알게 된 것 |
|---|---|---|
| 1 | IQR로 극단값 제거 | 고장 행의 99.76%, 정상 행의 30.93%가 같이 지워졌습니다. 값의 크기만으로는 이상을 가를 수 없었습니다. |
| 2 | 지워진 데이터 확인 | TP3, 오일 온도, 모터 전류가 통째로 고정된 구간이 7개(합계 164시간) 있었습니다. 고장 구간과는 겹치지 않아 학습에서 뺐습니다. |
| 3 | 센서 상관 확인 | TP2, DV_eletric, H1, COMP, MPG는 \|r\|이 0.94 이상으로 같이 움직였습니다(센서군 A). TP3와 Reservoirs는 r = 1.00입니다(센서군 B). |
| 4 | 압축기 동작 확인 | 정상일 때는 약 8.1 bar에서 부하를 시작하고 10.2 bar에서 멈추는 주기를 반복합니다. 누출 구간(E2)에서는 압력이 회복되지 않아 부하 운전이 계속됐습니다. |
| 5 | 분석 A: 10초 센서값 | 누출은 탐지했지만 학습 기간(Expanding, Sliding)에 따라 성능과 탐지 시점이 달랐습니다. |
| 6 | 분석 B: 1시간 요약 | 같은 1시간을 센서 요약 28개와 운전 특징 10개로 각각 표현해 비교했습니다. |

운전 특징은 부하·무부하·정지 비율, 부하 시작 횟수, 부하 지속 시간, 압력 변화율 등입니다.

<p>
<img src="images/slide05.jpg" width="48%">
<img src="images/slide07.jpg" width="48%">
</p>

## 결과

| 비교 | 센서 요약 | 운전 특징 |
|---|---|---|
| LR, Expanding, AP | 0.585 (28개) | 0.892 (10개) |
| RF, 학습 기간 4가지에 따른 AP 범위 | 0.57–0.84, 폭 0.27 (VIF 정리 후) | 0.65–0.71, 폭 0.06 |

- 운전 특징 중 부하 비율 하나만 쓴 LR의 AP가 0.706으로, 센서 요약 28개(0.585)보다 높았습니다.
- RF 최고 AP는 센서 요약에 Sliding 1개월을 쓴 0.843입니다. 운전 특징이 항상 더 높았던 것은 아닙니다.
- RF 중요도는 부하 비율(0.250), 부하 지속 시간 최대(0.218)와 평균(0.176)이 상위였고 세 개의 합이 0.644입니다. 중요도는 인과 기여율이 아닙니다.
- 무작위 5-fold로 평가하면 센서 요약의 RF 점수가 0.676에서 0.980으로 올랐고, 운전 특징은 0.689에서 0.694로 거의 그대로였습니다. 시간 순서를 섞은 점수는 운용 평가를 대신하지 못합니다.
- 같은 비교를 LR과 RF 두 모델로 돌려 봤습니다. 입력 표현과 학습 기간 모두 방향은 같았고 크기는 모델마다 달랐습니다. 값은 [`results/`](results)에 있습니다.

<p>
<img src="images/slide12.jpg" width="48%">
<img src="images/slide13.jpg" width="48%">
</p>

## 한계

- 평가한 고장이 3건(E2, E3, E4)입니다. 6월 이벤트 하나가 평가 양성 58개 중 47개를 차지합니다.
- 보고된 시각이 실제 누출 시작과 같다는 보장이 없습니다. 보고서 밖에서도 누출과 비슷한 운전(정지 비율 2% 미만, 부하 비율 30% 초과)이 84–104시간 보였지만 실제 고장인지는 확인하지 못했습니다.
- 계수 안정성은 해결하지 못했습니다. 부트스트랩 계수 변동(median_CV)은 센서 요약 2.148, VIF 제거 2.480, Ridge 1.110, 운전 특징 2.307이었습니다. 개별 계수를 해석하지 않았습니다.
- 1시간 윈도우가 끝난 뒤의 판단이라 즉시 탐지 성능은 확인하지 못했습니다.
- 공선성이 큰 센서 요약 28개로 학습한 LR은 입력의 소수점 자리만 달라져도 AP가 0.585에서 0.601로 바뀌었습니다. 이 모델의 점수는 작은 차이로 해석하지 않았습니다.

## 폴더 구성

```
.
├── notebooks/MetroPT3_analysis.ipynb   # 전체 분석(85셀, 셀마다 해설)
├── src/
│   ├── config.py                       # 센서 목록, 고장 구간, 피처 이름
│   ├── prepare_windows.py              # 원본 CSV → 운전 상태 → 1시간 윈도우 특징표
│   ├── evaluation.py                   # 피처 세트, LR/RF, Rolling Origin, 학습 기간 정책
│   └── run_experiments.py              # 입력 표현·학습 기간 비교를 LR/RF로 재실행
├── data/processed/metropt3_windows_1h.csv   # 윈도우 특징표(4,048행)
├── results/                            # run_experiments.py 결과
├── docs/team13_presentation.pdf        # 발표 자료
└── images/                             # README용 슬라이드 이미지
```

노트북이 전체 분석의 기준이고, `src/`에는 그중 윈도우 생성(1절), 평가 설계(4절), 학습 기간 비교(8절)를 스크립트로 옮겨 두었습니다. 이상 탐지 트랙(7절), 시각화, 부록은 노트북에만 있습니다.

## 실행

```bash
pip install -r requirements.txt

# 원본 CSV는 용량(약 218MB) 때문에 올리지 않았습니다. UCI에서 받아 압축을 풀어 주세요.
python src/prepare_windows.py --csv MetroPT3_AirCompressor_.csv
python src/run_experiments.py --windows data/processed/metropt3_windows_1h.csv
```

`run_experiments.py`는 SEED=0이고 노트북과 같은 값이 나옵니다(LR 센서 요약 0.585, 운전 특징 0.892 / RF VIF 정리 0.676, 운전 특징 0.689). 노트북은 `metropt_3_dataset.zip` 또는 `MetroPT3(AirCompressor).csv`를 같은 폴더에 두면 처음부터 끝까지 실행됩니다.

## 데이터 출처

Veloso, B., Ribeiro, R. P., Gama, J., Pereira, P. M. (2022). The MetroPT dataset for predictive maintenance. *Scientific Data*, 9, 764. https://doi.org/10.1038/s41597-022-01877-3

UCI Machine Learning Repository: https://doi.org/10.24432/C5VW3R
