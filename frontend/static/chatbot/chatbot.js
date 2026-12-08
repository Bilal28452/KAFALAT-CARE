(function () {
  function initializeChatbot() {
    const root = document.getElementById('kc-chatbot');
    if (!root) return;

    const panel = root.querySelector('#kc-chatbot-panel');
    const launcher = root.querySelector('.kc-chatbot__launcher');
    const closeButton = root.querySelector('.kc-chatbot__close');
    const form = root.querySelector('#kc-chatbot-form');
    const input = root.querySelector('#kc-chatbot-input');
    const messages = root.querySelector('#kc-chatbot-messages');
    const sendButton = form.querySelector('.kc-chatbot__send');
    const attachButton = root.querySelector('#kc-chatbot-attach');
    const voiceButton = root.querySelector('#kc-chatbot-voice');
    const voiceLanguage = root.querySelector('#kc-chatbot-speech-language');
    const voiceStatus = root.querySelector('#kc-chatbot-voice-status');
    const fileInput = root.querySelector('#kc-chatbot-document');
    const fileStatus = root.querySelector('#kc-chatbot-file-status');
    const fileName = root.querySelector('#kc-chatbot-file-name');
    const removeFileButton = root.querySelector('#kc-chatbot-file-remove');
    const consentContainer = root.querySelector('#kc-chatbot-document-consent');
    const consentCheckbox = root.querySelector('#kc-chatbot-consent');
    const endpoint = root.dataset.chatUrl;
    const summarizeEndpoint = root.dataset.summarizeUrl;
    const canSummarize = root.dataset.canSummarize === 'true';
    const csrfToken = form.querySelector('[name="csrfmiddlewaretoken"]').value;
    const conversation = [];
    let selectedFile = null;
    let recognition = null;
    let isListening = false;
    const maxDocumentBytes = 5 * 1024 * 1024;
    const allowedExtensions = ['.pdf', '.docx', '.txt'];

    function setOpen(isOpen) {
      panel.hidden = !isOpen;
      panel.setAttribute('aria-hidden', String(!isOpen));
      launcher.setAttribute('aria-expanded', String(isOpen));
      launcher.setAttribute(
        'aria-label',
        isOpen ? 'Close KafalatCare assistant' : 'Open KafalatCare assistant'
      );

      if (isOpen) {
        input.focus();
      } else {
        if (isListening && recognition) recognition.stop();
        launcher.focus();
      }
    }

    function appendMessage(text, isUser, downloadUrl, downloadLabel) {
      const message = document.createElement('div');
      message.className = isUser
        ? 'kc-chatbot__message kc-chatbot__message--user'
        : 'kc-chatbot__message';
      const paragraph = document.createElement('p');
      paragraph.textContent = text;
      message.appendChild(paragraph);
      let safeDownloadUrl = null;
      if (!isUser && typeof downloadUrl === 'string') {
        try {
          const candidate = new URL(downloadUrl, window.location.href);
          if (candidate.origin === window.location.origin &&
              candidate.pathname.endsWith('/accounts/chatbot/donations/summary.pdf')) {
            safeDownloadUrl = candidate.href;
          }
        } catch (_error) {
          // Ignore malformed or unsafe download URLs.
        }
      }
      if (safeDownloadUrl) {
        const link = document.createElement('a');
        link.className = 'kc-chatbot__download';
        link.href = safeDownloadUrl;
        link.textContent = downloadLabel || 'Download PDF';
        link.setAttribute('download', '');
        message.appendChild(link);
      }
      messages.appendChild(message);
      messages.scrollTop = messages.scrollHeight;
    }

    function setBusy(isBusy) {
      input.disabled = isBusy;
      sendButton.disabled = isBusy;
      attachButton.disabled = isBusy;
      voiceButton.disabled = isBusy || Boolean(selectedFile) || !recognition;
      removeFileButton.disabled = isBusy;
    }

    function clearSelectedFile() {
      selectedFile = null;
      fileInput.value = '';
      fileName.textContent = '';
      fileStatus.hidden = true;
      consentContainer.hidden = true;
      consentCheckbox.checked = false;
      input.placeholder = 'Write a message...';
      voiceButton.disabled = !recognition;
    }

    function setListening(listening) {
      isListening = listening;
      voiceButton.setAttribute('aria-pressed', String(listening));
      voiceButton.setAttribute('aria-label', listening ? 'Stop voice input' : 'Speak a message');
      voiceButton.title = listening ? 'Stop voice input' : 'Speak a message';
      voiceButton.classList.toggle('kc-chatbot__voice--listening', listening);
      voiceButton.innerHTML = listening
        ? '<i class="bi bi-stop-fill" aria-hidden="true"></i>'
        : '<i class="bi bi-mic-fill" aria-hidden="true"></i>';
    }

    const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (SpeechRecognition) {
      recognition = new SpeechRecognition();
      recognition.continuous = false;
      recognition.interimResults = true;
      recognition.maxAlternatives = 1;
      voiceButton.disabled = false;

      recognition.onstart = function () {
        setListening(true);
        voiceStatus.textContent = 'Listening… Speak now. Click the microphone again to stop.';
      };

      recognition.onresult = function (event) {
        let finalTranscript = '';
        let interimTranscript = '';
        for (let index = event.resultIndex; index < event.results.length; index += 1) {
          const transcript = event.results[index][0].transcript;
          if (event.results[index].isFinal) finalTranscript += transcript;
          else interimTranscript += transcript;
        }
        if (finalTranscript.trim()) {
          const separator = input.value.trim() ? ' ' : '';
          input.value = input.value.trim() + separator + finalTranscript.trim();
          input.focus();
          voiceStatus.textContent = 'Speech added to the message. Review it, then press Send.';
        } else if (interimTranscript.trim()) {
          voiceStatus.textContent = 'Listening: ' + interimTranscript.trim();
        }
      };

      recognition.onerror = function (event) {
        const messagesByError = {
          'not-allowed': 'Allow microphone access in your browser, then try again.',
          'service-not-allowed': 'This browser does not allow its speech recognition service.',
          'no-speech': 'No speech was detected. Try speaking a little louder.',
          network: 'Voice recognition needs an internet connection. You can type your message instead.'
        };
        voiceStatus.textContent = messagesByError[event.error] || 'Voice input stopped. You can type your message instead.';
      };

      recognition.onend = function () {
        setListening(false);
        if (voiceStatus.textContent.startsWith('Listening')) {
          voiceStatus.textContent = 'Voice input ended. Review your message, then press Send.';
        }
      };

      voiceButton.addEventListener('click', function () {
        if (isListening) {
          recognition.stop();
          return;
        }
        recognition.lang = voiceLanguage.value;
        try {
          recognition.start();
        } catch (_error) {
          voiceStatus.textContent = 'Voice input could not start. Check microphone permission and try again.';
        }
      });
    } else {
      voiceButton.disabled = true;
      voiceButton.title = 'Voice input is not supported by this browser. Try Chrome or Edge.';
      voiceStatus.textContent = 'Voice input is not supported by this browser. Try Chrome or Edge.';
    }

    function parseResponse(response) {
      return response.json().then(function (data) {
        if (!response.ok) {
          const error = new Error(data.message || 'The assistant is temporarily unavailable.');
          error.status = response.status;
          throw error;
        }
        return data;
      });
    }

    function showRequestError(error) {
      const message = error.status === 429
        ? 'The free AI usage limit has been reached. Please try again later.'
        : error.status && error.message
          ? error.message
          : 'The assistant is temporarily unavailable. Please try again later.';
      appendMessage(message, false);
    }

    launcher.addEventListener('click', function () {
      setOpen(panel.hidden);
    });

    closeButton.addEventListener('click', function () {
      setOpen(false);
    });

    root.addEventListener('keydown', function (event) {
      if (event.key === 'Escape' && !panel.hidden) {
        setOpen(false);
      }
    });

    attachButton.addEventListener('click', function () {
      if (!canSummarize) {
        appendMessage('Please sign in to a portal account before summarizing a document.', false);
        return;
      }
      fileInput.click();
    });

    fileInput.addEventListener('change', function () {
      const file = fileInput.files && fileInput.files[0];
      if (!file) return;

      const dotIndex = file.name.lastIndexOf('.');
      const extension = dotIndex >= 0 ? file.name.slice(dotIndex).toLowerCase() : '';
      if (!allowedExtensions.includes(extension)) {
        clearSelectedFile();
        appendMessage('Upload a PDF, DOCX, or TXT file.', false);
        return;
      }
      if (file.size > maxDocumentBytes) {
        clearSelectedFile();
        appendMessage('The file must be 5 MB or smaller.', false);
        return;
      }

      selectedFile = file;
      fileName.textContent = file.name;
      fileStatus.hidden = false;
      consentContainer.hidden = false;
      input.placeholder = 'Optional: what should the summary focus on?';
      input.focus();
    });

    removeFileButton.addEventListener('click', clearSelectedFile);

    form.addEventListener('submit', function (event) {
      event.preventDefault();
      if (sendButton.disabled) return;

      if (selectedFile) {
        if (!consentCheckbox.checked) {
          appendMessage('Please confirm the document privacy notice before uploading.', false);
          consentCheckbox.focus();
          return;
        }

        const instruction = input.value.trim();
        appendMessage(
          'Summarize document: ' + selectedFile.name +
          (instruction ? '\nFocus: ' + instruction : ''),
          true
        );
        input.value = '';
        const upload = new FormData();
        upload.append('document', selectedFile);
        upload.append('instruction', instruction);
        upload.append('consent', 'true');
        setBusy(true);

        fetch(summarizeEndpoint, {
          method: 'POST',
          credentials: 'same-origin',
          headers: { 'X-CSRFToken': csrfToken },
          body: upload
        })
          .then(parseResponse)
          .then(function (data) {
            if (typeof data.reply !== 'string' || !data.reply.trim()) {
              throw new Error('The assistant returned an invalid summary.');
            }
            appendMessage(data.reply, false);
            input.focus();
          })
          .catch(showRequestError)
          .finally(function () {
            setBusy(false);
            clearSelectedFile();
            input.focus();
          });
        return;
      }

      const text = input.value.trim();
      if (!text) return;

      appendMessage(text, true);
      input.value = '';
      const history = conversation.slice(-6);
      conversation.push({ role: 'user', content: text });
      setBusy(true);

      fetch(endpoint, {
        method: 'POST',
        credentials: 'same-origin',
        headers: {
          'Content-Type': 'application/json',
          'X-CSRFToken': csrfToken
        },
        body: JSON.stringify({ message: text, history: history })
      })
        .then(parseResponse)
        .then(function (data) {
          if (typeof data.reply !== 'string' || !data.reply.trim()) {
            throw new Error('The assistant returned an invalid response.');
          }
          appendMessage(data.reply, false, data.download_url, data.download_label);
          if (data.local === true) {
            // Local record answers must never be sent to the AI provider as chat history.
            conversation.pop();
          } else {
            conversation.push({ role: 'assistant', content: data.reply });
          }
          input.focus();
        })
        .catch(showRequestError)
        .finally(function () {
          setBusy(false);
          input.focus();
        });
    });

    root.querySelectorAll('.kc-chatbot__suggestion').forEach(function (suggestion) {
      suggestion.addEventListener('click', function () {
        input.value = suggestion.textContent.trim();
        form.requestSubmit();
      });
    });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initializeChatbot);
  } else {
    initializeChatbot();
  }
})();
