# smart-card-advisor — 합리적 소비를 돕는 AI 카드 추천 챗봇

강원대학교 AI융합학과 **오픈소스프로그래밍** 기말 프로젝트입니다.
PC KNIME으로 정제한 국내 인기 카드 CSV 2종(`data/cards/cards_cleaned.csv`, `data/cards/benefits_cleaned.csv`)을 단일 데이터 소스로 삼아, 웜 페이퍼 원장 스타일의 단일 챗봇 대화창에서 결제 전 보유 카드 비교·마이데이터 동적 실적 관리·원카드/투카드 순혜택 추천을 제공합니다.

## 핵심 기능 (단일 챗봇 인터페이스)
1. **결제 전 보유 카드 최적 추천**: 온라인 상품 URL(자동 가격 추출 및 미확인 시 금액 재질의), 오프라인 주소/상호/업종, 또는 채팅 입력창 이미지 첨부(결제화면 캡처)를 통해 보유 카드별 예상 할인액·실효 할인율·잔여 한도를 비교합니다.
2. **마이데이터 동적 실적·할인한도 조회**: 보유 카드별 당월 할인한도 사용률(전가맹점 2% 카드 80%, 네이버페이 5% 카드 20%)·전월 인정 실적·약관 제외 금액(혜택받은 거래 함정 포함) 및 최근 원시 결제 내역을 제공합니다.
3. **결제 내역 기반 카드 추천**: 카테고리별 소비 차트, 연회비 차감 원카드 TOP 10, 투카드(기존 유지 + 신규 1장) 시너지 분석 및 멀티턴 맥락 기반 후속 질의를 지원합니다.

## 프로젝트 구조
```text
smart-card-chatbot/
├── app.py                     # smart-card-advisor 순수 챗봇 Streamlit 앱
├── .streamlit/
│   └── config.toml            # 웜 페이퍼 원장·딥 포레스트 Streamlit 테마 설정
├── chatbot.py                 # URL/가격/캡처/오프라인 파서 + google-genai 멀티턴 챗봇·데모 폴백
├── engine.py                  # KNIME CSV 로더 + 동적 실적·함정·한도·원카드/투카드 엔진
├── collect_cards.py           # korean-card-catalog 기반 공식 카드 크롤러
├── test_engine.py             # 단위 테스트
├── colab_demo.ipynb           # Google Colab + cloudflared 3셀 실행 노트북
├── packages.txt               # Streamlit Community Cloud 한글 폰트(fonts-nanum)
├── requirements.txt
└── data/
    ├── cards/
    │   ├── cards_raw.csv          # 원본 카드 (1,507종)
    │   ├── benefits_raw.csv       # 원본 혜택 (6,516건)
    │   ├── cards_cleaned.csv      # [SSOT 1] PC KNIME 정제 인기 카드 (100종, 9대 카드사)
    │   └── benefits_cleaned.csv   # [SSOT 2] PC KNIME 정제 유효 혜택 (327건)
    └── mydata/
        └── persona_a_student.json # 페르소나 A 원시 마이데이터 (전가맹점 2% 80%·네이버페이 5% 20% 사용)
```

## PC KNIME 데이터 정제 요약
- `CSV Reader` → `Row Filter`(신용/체크, 9대 카드사, 연회비 ≤ 3만원, 특수·지자체 제외, 인기 라인업 포함) → `Reference Row Filter`(유효 혜택 보유) → `Row Sampling`(카드사별 층화추출 100종, Seed 42) → `Column Filter`(`image_url` 유지) → `Missing Value`(숫자 `0`) → `CSV Writer`
- 시각화: `Color Manager`(`type`) → `Bar Chart`(카드사별 분포) & `Scatter Plot`(전월실적 vs 연회비)

## 실행 및 테스트
1. 프로젝트 루트에 `.env` 파일 작성:
   ```text
   GOOGLE_API_KEY=your_gemini_api_key
   ```
   *(미설정 시 자동으로 데모 폴백 모드로 동작)*
2. 로컬 실행 / 테스트:
   ```bash
   source .venv/bin/activate
   python -m unittest test_engine.py -v
   streamlit run app.py
   ```
3. Google Colab 시연: `colab_demo.ipynb`를 Colab에서 열어 3개 셀을 순서대로 실행합니다.
4. Streamlit Community Cloud 배포: 저장소 연결 후 Main file path를 `app.py`로 지정하고, App settings → Secrets에 `GOOGLE_API_KEY = "your_gemini_api_key"`를 등록합니다(`packages.txt`로 한글 폰트 `fonts-nanum` 자동 설치, 키 미설정 시 데모 폴백 동작).
