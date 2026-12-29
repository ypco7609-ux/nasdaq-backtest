# 나스닥 포트폴리오 백테스트

TQQQ·QQQI·QQQ 등 13종목의 과거 가격 데이터(2026-12-28 조정종가 기준)로 포트폴리오 전략과 한·미 세법을 반영한 백테스트를 브라우저에서 바로 돌려볼 수 있는 무료 도구입니다. 별도 설치나 로그인 없이 열면 바로 계산됩니다. 세금 국가는 **한국 / 미국 / UAE (두바이)**를 버튼으로 바로 바꿀 수 있고, 종가는 `data/prices.json`으로 매일 자동으로 갱신됩니다(연결이 안 되면 내장 데이터 사용).

A free, single-page browser backtest tool for Nasdaq portfolios (TQQQ, QQQI, QQQ and 13 tickers, adjusted closes through 2026-12-28) with Korean and US tax rules built in. Quick tax-country buttons for Korea / USA / UAE (Dubai); closing prices update daily from `data/prices.json` (with built-in fallback). No install or login required.

- 한국어 유튜브: [쭌이의 미장노트](https://www.youtube.com/channel/UCW2AZyK5xPT1LO3xujV2BZg)
- English YouTube: [Jjun's US Market Note](https://www.youtube.com/@jjunusmarketnote)

## 이 저장소 구성
- `index.html` — 백테스트 화면 (단일 파일, React 번들 인라인)
- `data/prices.json` — 13종목 조정종가·배당 압축 데이터 (Yahoo Finance 기준, 매일 갱신)
- `update_prices.py` — Yahoo Finance에서 조정종가를 받아 `data/prices.json`을 다시 만드는 스크립트
- `.github/workflows/update_prices.yml`(저장소 관리자가 추가하면 활성) — 매일 KST 06:30(UTC 21:30, 월~금) 자동 갱신 워크플로
- `blacksmith-dwarf/` — 별도 게임(대장장이 난쟁이)

## 면책 / Disclaimer
투자 조언이 아닙니다. 과거 수익률은 미래의 수익을 보장하지 않으며, 모든 투자 판단과 책임은 사용자 본인에게 있습니다.
This is not investment advice. Past performance does not guarantee future results. All investment decisions and their consequences are your own.
