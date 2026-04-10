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

                const themesDetails = result.results.map(t => `
                    <div class="theme-result" style="margin-bottom: 20px;">
                        <strong>• ${t.name}</strong> (Важность: ${t.importance})
                        <div style="margin-top: 8px; padding-left: 10px; border-left: 3px solid #a78bfa;">
                            ${t.chunks.length > 0
                                ? t.chunks.map(chunk => `<p style="margin: 6px 0; color: #374151;">${chunk}</p>`).join('')
                                : '<p style="color: #9ca3af;">Релевантная информация не найдена</p>'
                            }
                        </div>
                    </div>
                `).join('');

                resultsContent.innerHTML = `
                    <div class="analysis-success">
                        <p><strong style="color: #059669;">✓ Анализ завершен успешно!</strong></p>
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
