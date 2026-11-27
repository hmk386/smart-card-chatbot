# Smart Card Advisor — 합리적 소비를 돕는 AI 카드 추천 챗봇

    PC KNIME으로 정제한 국내 카드 CSV 2종(`data/cards_cleaned.csv`, `data/benefits_cleaned.csv`)을 단일 데이터 소스로 삼아, 보유 카드 결제 전 할인
    비교·마이데이터 동적 실적 계산·원카드/투카드 순혜택 추천을 제공합니다.

## 주요 기능
    1. **결제 전 보유 카드 최적 추천**: 온라인 URL 크롤링, 온라인 결제화면 캡처(Gemini 멀티모달), 오프라인 업종·상호 입력
    2. **마이데이터 동적 실적·한도 관리**: 공과금·상품권·`'혜택받은 거래'` 함정을 약관 대조로 런타임 계산
    3. **소비 내역 기반 카드 추천**: 연회비 차감 원카드 TOP 10 및 투카드 시너지 분석

## 실행 환경
    - 개발·편집: WSL Ubuntu (Linux)
    - 라이브 시연: Google Colab (`colab_demo.ipynb`) + Streamlit + Localtunnel
