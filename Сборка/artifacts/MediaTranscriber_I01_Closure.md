# MediaTranscriber I01 — итог 29.11.2026

**ACCEPTED_WITH_LIMITATIONS** по изменённому критерию владельца от 18:33 EET. A/B/G0/G1/G2 приняты в ранее установленных границах. G3 — частичная функциональная квалификация, завершена по решению владельца. V01 NOT_STARTED.

| Проверка | Результат |
|---|---|
| I01-A video 884.5867 s | PASS; 119 segments, Markdown 30522 B |
| I01-C два задания одной сессии 3c052b6ac5f063fd3fe36d716c54bb0f | PASS: video 75.008 s/30 segments, SHA256 56ec1a0cf3401319a5724f5ac5c9f566f2f8b12165ad2f1879dcb8783f11cfc2; audio 75 s/24 segments, SHA256 ddfbd3abb23c34d4e4f384aed71a65aa7d63eb122f9a5f245abca73fbd54432b |
| Неверный audio stream | PASS, предыдущий Markdown сохранён |
| Q27 -> ASR -> Q27 same-session inference | PASS 9882997d99aeb41ef08b9480adf98ca6 |
| Обычный запрос | PASS 61ff040c26345fc4169a1cc9d64c0a9b |
| Cancel-ready, закрытие Pi | PASS 5f42be7b61582c32f3db2460025fbf55 / 098ae7e1550d9176738eabcfe72e771a |
| Q27 -> ASR -> Inkling | PASS 8d33c7a3adcc52a57d6b820310493b0a |
| Active worker: запрет смены, отмена, no publication, restore | PASS attempt fa17ce9442bc496291ef0bc6b4672088 |
| Inkling -> ASR -> Inkling / Flash | PASS 5586a7edda7f9bdf55ba84485098ec77 / ace4c94d47f271de2422bd42a80c965d |
| Flash -> ASR -> Flash/Q27 | BLOCKED_BY_RESOURCE_CONSTRAINT, preflight swap guard; переходы не запущены |
| Gateway SSE/FIM API, stream lease, disconnect lease release; MCP Docker/SearXNG; Pi read tool | PASS в проверенных границах; не scheduler proof |
| Прямой TCP socket, swap guard | PASS read-only live evaluation, не полный переход |
| Thermal worker refusal | Восстановление PASS, причина флага неизвестна, последующая обработка PASS |
| Финальный штатный reboot | PASS boot f34b75a0-7f16-4adb-bda6-cdc92b18d51e; health 21/21, swap 0, реальный Pi HTTP 200, I01_FINAL_Q27_OK |
| YouTube package | PASS installation/version; end-to-end NOT_RUN, разрешённого источника нет |

## Незакрытые критерии
NOT_RUN / NOT_FULLY_VALIDATED: реальные конкурентные admission transitions при активном Pi/tool-loop/queue, Gateway stream/pipeline/detached sync call, прямом запросе; полный live packet fence и конфликтующие старты при ASR; native Strata reservation/active/queue/disconnect и HTTP 409 на GPU; потеря связи, искусственное прерывание controller, reboot из ASR_READY/ASR_BUSY. Legacy pipeline live (нет рабочего Flash Ollama), Continue UI и полный IDE MCP regression отдельно не закрыты. Изолированные G2 tests и live read-only guards не заменяют эти проверки. YouTube E2E, полная thermal/long-context/model qualification и V01 quality validation не закрыты. F01/F07 REVALIDATE, F04 KNOWN. После финального reboot подтверждён launcher Pi и inference, GUI IDE_OK подтверждён до reboot; отдельный GUI replay не проводился. Инцидент Extension Host восстановлен перезапуском IDE, причина не установлена.

## Evidence
Lenovo ~/MediaTranscriber/I01-C-G3/, сервер /srv/ai-test/MediaTranscriber-I01/G3-v1/, root-owned результаты /var/lib/ailab-i01c/results/. Flash evidence G3-v1/flash-swap-limitation. Финальный log final-v1/pi-final-postboot.log SHA256 0c761f0e0fd7491de064b57363f9e8ce50d939e153c2b6410a9291ebf9efee24. Секреты, capability и личные медиа/стенограммы не переносить в Git. [Паспорт v52](../../Паспорт_лаборатории_v52.md), [runbook](../57_MediaTranscriber.md). I01 закрыт в пределах решения владельца, не полная G3 qualification.

## Эксплуатационная дельта 29.11.2026 (после закрытия I01)
Первый реальный пользовательский цикл: видео 13:49, SUCCESS, transcript.md 20350 bytes, attempt 995e3d0f9f8e49778e877df667afc482, SHA256 cc7ca15766c071a091dab4aec1f12661b7e1fc072ab2251e820961757f891e8b; Q27 выполнила содержательный анализ. Это evidence пригодности, не измерение WER. Выявлен UX-дефект: кратковременное уведомление и возврат ASR_READY скрывали терминальный результат. Установлена клиентская дельта asr_adapter.ts SHA256 6b027fc4ac2ef05f8b3560b50d7cb60d2e125f0c91ff256fdbd64d7e66316a5f: независимый постоянный setWidget, прогресс и классификация exit codes, результат сохраняется в текущей Pi-сессии при переходах режима. 10 целевых и 9 регрессионных mock tests PASS; реальное визуальное отображение после загрузки новой версии ещё не подтверждено. Backup и evidence: ~/MediaTranscriber/I01-C-G3/result-ui-v1/. Сервер, guards, model switch и asr_client.py неизменны. Активация после повторного открытия Pi. Периодический сбой запуска Pi оставлен на диагностику при воспроизведении; launcher с диагностическим журналированием, SHA256 d85ef72ec754bd5d31052034014fb30c60c814d59d0f5d85e2106cf90ea21ac6. Первопричина не установлена. V01 не начат.

Дополнительная проверка 29.11.2026 19:58–19:59 EET: установленный asr_adapter.ts совпадает с кандидатом; 19/19 mock tests повторно PASS. Реальный Pi 1.0.3 TUI в изолированном HOME с mock ASR backend: SUCCESS widget и INPUT_ERROR widget визуально подтверждены по PTY, exit 0 (REAL_TUI_SUCCESS_WIDGET_PASS, REAL_TUI_ERROR_WIDGET_PASS, ISOLATED_PI_TUI_RESULT_WIDGET_PASS). Evidence: ~/MediaTranscriber/I01-C-G3/result-ui-v1/test-result-tui.py, result-ui-tui.log. Production ASR не запускался, сервер в LLM/Q27, swap 0, guards unchanged. Текущий ранее запущенный Pi загрузит новую версию при следующем открытии. Отдельная live GUI-проверка с настоящим ASR не проводилась; новых циклов квалификации не начинать.
