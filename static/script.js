document.addEventListener('DOMContentLoaded', function(){
  const input = document.getElementById('passwordInput');
  const btn = document.getElementById('checkBtn');
  const feedback = document.getElementById('feedback');
  const attemptsList = document.getElementById('attemptsList');

  async function checkPassword(){
    const pw = input.value || '';
    if (!pw) {
      feedback.innerHTML = '<div class="failure">Type a password first.</div>';
      return;
    }
    btn.disabled = true;
    const res = await fetch('/api/check', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({password: pw, level: window.GAME.level})
    });
    const data = await res.json();
    btn.disabled = false;
    if (!data.ok) {
      feedback.innerHTML = `<div class="failure">${data.msg || 'Error'}</div>`;
      return;
    }
    if (!data.passed) {
      feedback.innerHTML = `<div class="failure"><span class="hint">Hint:</span> ${data.message}</div>`;
      const li = document.createElement('li');
      li.textContent = `Attempt ${data.attempts}: "${pw}" → ${data.message}`;
      attemptsList.prepend(li);
      input.value = '';
      input.focus();
    } else {
      let pts = data.points_awarded ? ` +${data.points_awarded} pts` : '';
      feedback.innerHTML = `<div class="success">${data.message}${pts} (Total: ${data.total_points || ''})</div>`;
      const li = document.createElement('li');
      li.textContent = `Attempt ${data.attempts}: "${pw}" → success${pts}`;
      attemptsList.prepend(li);
      input.value = '';
      input.disabled = true;
      btn.disabled = true;
    }
  }

  btn.addEventListener('click', checkPassword);
  if (input) {
    input.addEventListener('keydown', function(e){
      if (e.key === 'Enter') {
        e.preventDefault();
        checkPassword();
      }
    });
  }
});
