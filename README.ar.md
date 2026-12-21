# archit-dz (BEA-DZ)

**[English](README.md)** · **[العربية](README.ar.md)**

محرك هندسة معمارية جزائري متكامل لتوليد المخططات والتحقق التنظيمي والتقدير الكمي والمالي بالدينار الجزائري (`DZD`). يحوّل ملف **`project.arch.json`** واحدًا مدقَّقًا إلى:
- مخططات **AutoCAD `.dxf`** + **`.svg`** + **`.png`** (الطوابق، الكوفراج، المقطع، الواجهة، مخطط الكتلة)
- عارض تفاعلي **`studio_viewer.html`**
- جدول كمي ومالي **`DQE_Devis.xlsx`** ومذكرة **`Notice_Devis.pdf`**
- مدقّق تنظيمي لـ **`RPA 2024`** و**`CBA 93`** و**`DTR C3.2/4`** عبر **58 ولاية جزائرية**.

## التشغيل السريع

```bash
pip install -e ".[dev]"
python -m archit_dz.cli validate projects/villa_r1_alger_demo/project.arch.json
python -m archit_dz.cli build projects/villa_r1_alger_demo/project.arch.json --out projects/villa_r1_alger_demo/output
pytest -q
```

> **تنبيه مهني:** نتائج التسليح الأولي والأسعار التقديرية استرشادية ولا تُغني عن مصادقة مهندس معماري معتمد (`CNOA`) ومهندس مدني وهيئة المراقبة التقنية (`CTC`).

## الترخيص

[Apache-2.0](LICENSE)
