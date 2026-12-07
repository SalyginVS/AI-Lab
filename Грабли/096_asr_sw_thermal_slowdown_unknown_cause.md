---
tags: [грабли, asr, gpu]
дата: 2026-12-07
компонент: ASR guard / NVIDIA
---

# 096 — SW Thermal Slowdown при низкой температуре ядра

Симптом: worker отказал при 54 °C, лимит 300 Вт, SW Thermal Slowdown Active, HW thermal Not Active, SW thermal counter 0 мкс. Memory Current Temp N/A. Восстановление LLM PASS. Повтор того же задания SUCCESS, peak 70 °C, 230 измерений без активных thermal flags.

Причина UNKNOWN: показание драйвера не доказывает реальный перегрев или ложное срабатывание. Не менять 83 °C/300 Вт или thermal flags на основании одного события. При повторении сохранить сырые локальные серверные показания, прекратить повторные запуски до диагностики. [ADR-037](../Решения/operational/ADR-037_MediaTranscriber_Exclusive_ASR.md), [паспорт v54](../Паспорт_лаборатории_v54.md).
