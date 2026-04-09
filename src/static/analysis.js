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
                
                const themesDetails = themesData.map(t => `
                    <div class="theme-result">
                        <strong>• ${t.name}</strong> (Важность: ${t.importance})
                        <br><span style="margin-left: 20px; color: #666;">Ключевые слова: ${t.keywords.join(', ')}</span>
                    </div>
                `).join('');
                
                resultsContent.innerHTML = `
                    <div class="analysis-success">
                        <p><strong style="color: #059669;">✓ ${result.message}</strong></p>
                        <hr style="margin: 15px 0; border: none; border-top: 1px solid #e5e7eb;">
                        <p><strong>Статистика анализа:</strong></p>
                        <ul style="margin: 10px 0; padding-left: 20px;">
                            <li>Проанализировано тем: <strong>${result.themes_analyzed}</strong></li>
                            <li>${result.details}</li>
                        </ul>
                        <hr style="margin: 15px 0; border: none; border-top: 1px solid #e5e7eb;">
                        <p><strong>Детали загруженных тем для анализа:</strong></p>
                        <div style="margin-top: 10px; padding-left: 10px; border-left: 3px solid #a78bfa;">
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
