document.addEventListener('DOMContentLoaded', function() {
    const analyzeBtn = document.getElementById('analyzeBtn');
    
    if (!analyzeBtn) return;
    
    analyzeBtn.addEventListener('click', async function() {
        const btn = this;
        const resultsSection = document.getElementById('resultsSection');
        const resultsContent = document.getElementById('resultsContent');
        
        btn.disabled = true;
        btn.textContent = 'Выполняется анализ...';
        resultsContent.textContent = 'Анализ выполняется, пожалуйста подождите...';
        resultsSection.style.display = 'block';
        
        try {
            // Отправляем POST запрос на сервер
            console.log('Отправляем POST запрос на сервер...');
            const response = await fetch(analysisUrl, {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                },
                body: JSON.stringify({ themes: themesData })
            });
            
            console.log('Ответ получен. Статус:', response.status);
            const result = await response.json();
            console.log('Результаты анализа с сервера:', result);
            
            // Выводим результат в окно
            if (result.status === 'success') {
                console.log('Анализ выполнен успешно');

                const esc = (s) => String(s == null ? '' : s)
                    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');

                const renderSources = (sources) => {
                    if (!sources || sources.length === 0) return '';
                    const items = sources.map(src => {
                        const label = esc(src.label);
                        const inner = src.url
                            ? `<a href="${esc(src.url)}" class="source-link" target="_blank" rel="noopener">${label}</a>`
                            : label;
                        return `<li class="source-item">${inner}</li>`;
                    }).join('');
                    return `
                        <div class="theme-sources">
                            <span class="sources-title">Источники:</span>
                            <ul class="sources-list">${items}</ul>
                        </div>`;
                };

                const themesDetails = result.results.map(t => {
                    const body = (t.found > 0 && t.summary)
                        ? `<p class="theme-summary">${esc(t.summary)}</p>${renderSources(t.sources)}`
                        : `<p class="theme-empty">Релевантная информация в базе знаний не найдена.</p>`;
                    return `
                        <div class="theme-result">
                            <div class="theme-result-head">
                                <strong>${esc(t.name)}</strong>
                                <span class="theme-result-importance">Важность: ${esc(t.importance)}</span>
                            </div>
                            <div class="theme-result-body">${body}</div>
                        </div>`;
                }).join('');

                const provider = result.provider
                    ? `<p class="analysis-provider">Резюме подготовлено моделью: <strong>${esc(result.provider)}</strong></p>`
                    : '';

                resultsContent.innerHTML = `
                    <div class="analysis-success">
                        <p><strong style="color: #059669;">✓ Анализ завершён успешно!</strong></p>
                        ${provider}
                        <hr style="margin: 15px 0; border: none; border-top: 1px solid #e5e7eb;">
                        <div style="margin-top: 10px;">
                            ${themesDetails}
                        </div>
                    </div>
                `;
            } else {
                console.error('Ошибка анализа:', result.message);
                resultsContent.innerHTML = `<div class="analysis-error"><strong style="color: #dc2626;">✗ Ошибка анализа:</strong> ${result.message}</div>`;
            }
        } catch (error) {
            console.error('Ошибка при отправке запроса:', error);
            resultsContent.innerHTML = `<div class="analysis-error"><strong style="color: #dc2626;">✗ Ошибка при отправке запроса:</strong> ${error.message}</div>`;
        } finally {
            btn.disabled = false;
            btn.textContent = 'Начать анализ';
        }
    });
});
