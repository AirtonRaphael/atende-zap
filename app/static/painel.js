(function () {
  "use strict";
  var INTERVALO_CONVERSA = 4000, INTERVALO_LISTA = 10000;

  // Barra lateral: chips de filtro + lista, atualizados a cada 10 s e ao trocar o filtro.
  var barra = document.getElementById("barra-lista");
  if (barra) {
    var filtro = barra.dataset.filtro || "todas", pedido = 0;
    var recarregar = function () {
      var n = ++pedido;
      var q = "?status=" + encodeURIComponent(filtro);
      if (barra.dataset.ativa) q += "&ativa=" + encodeURIComponent(barra.dataset.ativa);
      return fetch("/painel/barra" + q, { credentials: "same-origin" })
        .then(function (r) { return r.ok ? r.text() : null; })
        .then(function (html) { if (html !== null && n === pedido) barra.innerHTML = html; })
        .catch(function () {});
    };
    barra.addEventListener("click", function (e) {
      var chip = e.target.closest("button[data-filtro]");
      if (!chip) return;
      filtro = chip.dataset.filtro;
      try {
        document.cookie = "filtro_barra=" + filtro + "; path=/painel; max-age=31536000; SameSite=Lax";
      } catch (err) {}
      Array.prototype.forEach.call(barra.querySelectorAll("button[data-filtro]"), function (b) {
        b.setAttribute("aria-pressed", b === chip ? "true" : "false");
      });
      recarregar().then(function () {
        var novo = barra.querySelector('button[data-filtro="' + filtro + '"]');
        if (novo) novo.focus();
      });
    });
    setInterval(function () { if (!document.hidden) recarregar(); }, INTERVALO_LISTA);
  }

  var conversa = document.getElementById("conversa");
  if (!conversa) return;
  var id = conversa.dataset.id, status = conversa.dataset.status;
  var ultimo = parseInt(conversa.dataset.ultimo, 10) || 0;
  var historico = document.getElementById("historico");
  var form = document.getElementById("form-envio");
  var campo = document.getElementById("texto");
  var botao = document.getElementById("enviar");
  var erro = document.getElementById("erro-envio");
  var buscando = false;
  var rascunho = "rascunho-conversa-" + id;  // texto não enviado sobrevive ao reload

  try {
    var guardado = sessionStorage.getItem(rascunho);
    if (guardado && !campo.value) campo.value = guardado;
    sessionStorage.removeItem(rascunho);
  } catch (e) {}

  function rolarAoFim() { historico.scrollTop = historico.scrollHeight; }

  function atualizar() {
    if (buscando) return Promise.resolve();
    buscando = true;
    return fetch("/painel/conversas/" + id + "/novas?depois=" + ultimo, { credentials: "same-origin" })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (dados) {
        if (!dados) return;
        if (dados.status !== status) {
          try { sessionStorage.setItem(rascunho, campo.value); } catch (e) {}
          window.location.reload();
          return;
        }
        if (!dados.html.trim()) return;
        var colado = historico.scrollHeight - historico.scrollTop - historico.clientHeight < 80;
        var vazio = document.getElementById("sem-mensagens");
        if (vazio) vazio.remove();
        historico.insertAdjacentHTML("beforeend", dados.html);
        var itens = historico.querySelectorAll("li[data-id]");
        ultimo = parseInt(itens[itens.length - 1].dataset.id, 10) || ultimo;
        if (colado) rolarAoFim();
      })
      .catch(function () {})
      .then(function () { buscando = false; });
  }

  function mostrarErro(texto) {
    erro.textContent = texto || "";
    erro.hidden = !texto;
  }

  function enviar() {
    var texto = campo.value.trim();
    if (!texto || botao.disabled) return;
    botao.disabled = true;
    mostrarErro("");
    fetch(form.action, {
      method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8" },
      body: "texto=" + encodeURIComponent(texto)
    }).then(function (r) { return r.json(); })
      .then(function (dados) {
        if (dados.ok) {
          campo.value = "";
          try { sessionStorage.removeItem(rascunho); } catch (e) {}
           return atualizar().then(rolarAoFim); }
        mostrarErro(dados.erro || "Não foi possível enviar.");
      })
      .catch(function () { mostrarErro("Não foi possível enviar. Verifique a conexão."); })
      .then(function () { botao.disabled = false; campo.focus(); });
  }

  form.addEventListener("submit", function (e) { e.preventDefault(); enviar(); });
  campo.addEventListener("keydown", function (e) {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); enviar(); }
  });

  rolarAoFim();
  setInterval(function () { if (!document.hidden) atualizar(); }, INTERVALO_CONVERSA);
})();
