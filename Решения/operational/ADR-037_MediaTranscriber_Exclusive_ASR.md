---
tags: [adr, asr, эксплуатация, pi]
дата: 2026-11-29
статус: Accepted with limitations — installed
---
# ADR-037: MediaTranscriber в эксклюзивном режиме AI-Lab

Решение владельца 29.11.2026: завершить I01 после штатного reboot, нулевого swap, проверки Pi и установки YouTube-компонента; дополнительные квалификационные сценарии отменены. V01 не начат. ADR-036 и исторические доказательства сохраняются.

## Реализованное решение
- Whisper large-v3 / Faster-Whisper / CTranslate2 FP16, отдельный ASR worker вместо одновременной загрузки LLM. Переиспользуется MBIP с lock, native Strata telemetry/unload, сетевым барьером и release.
- Pi: /asr после подтверждения drain владельцем, /transcribe job.yaml, последовательные задания, атомарная публикация Markdown после серверного доказательства. /model возвращает выбранный профиль, обычный запрос — исходный.
- Gateway HTTPX без idle upstream keepalive; bounded retry только точного отказа до захвата MBIP lock; Strata допускает подтверждённый idle-slot с cached context; launcher следует фактическому backend.
- Lease и recovery timer на сервере; сохранены 300 W, thermal flags, swap=0, exclusive GPU, release (VRAM used не более 512 MiB, free не менее 23500 MiB, MemAvailable не менее 32 GiB, без compute consumers), socket guards, fixed sudo actions. Владелец принимает остаточный скрытый scheduler risk Ollama при drain; глобальная idle-гарантия Ollama не доказана.
- RAG retired; Gateway и Docker/SearXNG сохранены. Boot Ollama, три профиля LLM сохранены.

## Допуск
Локальные audio/video и основные переходы приняты. Flash -> ASR BLOCKED_BY_RESOURCE_CONSTRAINT; Flash как target из ASR проверен. YouTube установлен, end-to-end NOT_RUN. Не квалифицированы полный конкурентный допуск, потеря связи, искусственное прерывание controller, reboot из ASR_READY/ASR_BUSY и live native Strata reservation/queue/disconnect. Штатное закрытие Pi, отмена и восстановление после worker error проверены. Новые циклы не начинать. Реальный пользовательский цикл подтверждает практическую пригодность; количественная оценка качества не проводилась. Последующая клиентская дельта: постоянный блок результата Pi и диагностика launcher; границы проверки зафиксированы в итоговом отчёте.

Критерий завершения — достаточность для практической цели при допустимом риске, а не исчерпывающая квалификация всей лаборатории. Некритические ограничения документируются, трудозатраты владельца учитываются; обязательные защиты сохраняются.

[Паспорт v52](../../Паспорт_лаборатории_v52.md) · [runbook 57](../../Сборка/57_MediaTranscriber.md) · [итог I01](../../Сборка/artifacts/MediaTranscriber_I01_Closure.md).
