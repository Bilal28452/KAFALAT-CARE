(function () {
  function initializeChatbot() {
    const root = document.getElementById('kc-chatbot');
    if (!root) return;

    const panel = root.querySelector('#kc-chatbot-panel');
    const launcher = root.querySelector('.kc-chatbot__launcher');
    const closeButton = root.querySelector('.kc-chatbot__close');
    const newChatButton = root.querySelector('#kc-chatbot-new');
    const historyToggle = root.querySelector('#kc-chatbot-history-toggle');
    const historyPanel = root.querySelector('#kc-chatbot-history');
    const historyList = root.querySelector('#kc-chatbot-history-list');
    const clearHistoryButton = root.querySelector('#kc-chatbot-clear-history');
    const startQuizButton = root.querySelector('#kc-chatbot-start-quiz');
    const learningProgressButton = root.querySelector('#kc-chatbot-learning-progress');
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
    const conversationsEndpoint = root.dataset.conversationsUrl;
    const learningEndpoint = root.dataset.learningUrl;
    const isAuthenticated = root.dataset.isAuthenticated === 'true';
    const isStudent = root.dataset.isStudent === 'true';
    const canSummarize = root.dataset.canSummarize === 'true';
    const csrfToken = form.querySelector('[name="csrfmiddlewaretoken"]').value;
    const welcomeTemplate = messages.querySelector('.kc-chatbot__welcome').cloneNode(true);
    const suggestionsTemplate = messages.querySelector('.kc-chatbot__suggestions').cloneNode(true);
    const learningTools = messages.querySelector('.kc-chatbot__learning-tools');
    const learningToolsTemplate = learningTools ? learningTools.cloneNode(true) : null;
    let activeConversationId = null;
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

    function resetMessages() {
      const initialContent = [welcomeTemplate.cloneNode(true), suggestionsTemplate.cloneNode(true)];
      if (learningToolsTemplate) initialContent.push(learningToolsTemplate.cloneNode(true));
      messages.replaceChildren(...initialContent);
      bindSuggestions();
      bindLearningTools();
    }

    function appendLearningCard(title, lines) {
      const card = document.createElement('section');
      card.className = 'kc-chatbot__learning-card';
      const heading = document.createElement('h3');
      heading.textContent = title;
      card.appendChild(heading);
      lines.forEach(function (line) {
        const paragraph = document.createElement('p');
        paragraph.textContent = line;
        card.appendChild(paragraph);
      });
      messages.appendChild(card);
      messages.scrollTop = messages.scrollHeight;
      return card;
    }

    function learningRequest(payload) {
      return fetch(learningEndpoint, {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrfToken },
        body: JSON.stringify(payload)
      }).then(parseResponse);
    }

    function showLearningProgress() {
      fetch(learningEndpoint, { credentials: 'same-origin' })
        .then(parseResponse)
        .then(function (data) {
          const card = appendLearningCard('Your learning progress', [
            'Study level: ' + data.grade,
            'Quiz scores are practice results, not an IQ measurement.'
          ]);
          if (!data.recent_results.length) {
            const empty = document.createElement('p');
            empty.textContent = 'Complete a quiz to start building your progress history.';
            card.appendChild(empty);
            return;
          }
          data.subject_summary.forEach(function (summary) {
            const line = document.createElement('p');
            line.textContent = summary.subject + ' average: ' + summary.average_score + '% - ' + summary.level + ' (' + summary.attempts + ' quizzes)';
            card.appendChild(line);
          });
          const clearButton = document.createElement('button');
          clearButton.type = 'button';
          clearButton.className = 'kc-chatbot__quiz-choice';
          clearButton.textContent = 'Clear quiz history';
          clearButton.addEventListener('click', function () {
            if (!window.confirm('Delete your saved learning quiz results?')) return;
            fetch(learningEndpoint, {
              method: 'DELETE',
              credentials: 'same-origin',
              headers: { 'X-CSRFToken': csrfToken }
            })
              .then(parseResponse)
              .then(function () {
                card.remove();
                appendLearningCard('Learning history cleared', ['Your saved quiz scores have been deleted.']);
              })
              .catch(showRequestError);
          });
          card.appendChild(clearButton);
          data.recent_results.forEach(function (result) {
            const line = document.createElement('p');
            line.textContent = result.subject + ': ' + result.score + '% - ' + result.level;
            card.appendChild(line);
          });
        })
        .catch(showRequestError);
    }

    function showQuizQuestion(quiz, questionIndex, answers) {
      if (questionIndex >= quiz.questions.length) {
        learningRequest({ action: 'submit', quiz_id: quiz.quiz_id, answers: answers })
          .then(function (result) {
            appendLearningCard(
              result.level + ' | ' + result.score + '%',
              [quiz.subject + ': ' + result.correct + ' of ' + result.total + ' correct.', result.next_step]
            );
            result.feedback.forEach(function (item, index) {
              appendLearningCard(
                (item.correct ? 'Correct' : "Let's learn this one") + ' | Question ' + (index + 1),
                [item.prompt, 'Answer: ' + item.correct_answer, item.explanation]
              );
            });
          })
          .catch(showRequestError);
        return;
      }

      const question = quiz.questions[questionIndex];
      const card = appendLearningCard(
        quiz.subject + ' quiz | ' + (questionIndex + 1) + ' of ' + quiz.questions.length,
        [quiz.grade + ' | ' + question.prompt]
      );
      question.choices.forEach(function (choice, choiceIndex) {
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'kc-chatbot__quiz-choice';
        button.textContent = choice;
        button.addEventListener('click', function () {
          card.querySelectorAll('button').forEach(function (answerButton) {
            answerButton.disabled = true;
          });
          answers.push(choiceIndex);
          showQuizQuestion(quiz, questionIndex + 1, answers);
        });
        card.appendChild(button);
      });
    }

    function startLearningQuiz() {
      fetch(learningEndpoint, { credentials: 'same-origin' })
        .then(parseResponse)
        .then(function (data) {
          const card = appendLearningCard('Choose a subject', ['Questions are selected for ' + data.grade + '.']);
          data.subjects.forEach(function (subject) {
            const button = document.createElement('button');
            button.type = 'button';
            button.className = 'kc-chatbot__quiz-choice';
            button.textContent = subject;
            button.addEventListener('click', function () {
              card.remove();
              learningRequest({ action: 'start', subject: subject })
                .then(function (quiz) { showQuizQuestion(quiz, 0, []); })
                .catch(showRequestError);
            });
            card.appendChild(button);
          });
        })
        .catch(showRequestError);
    }

    function bindLearningTools() {
      if (!isStudent) return;
      const start = messages.querySelector('#kc-chatbot-start-quiz');
      const progress = messages.querySelector('#kc-chatbot-learning-progress');
      if (start) start.addEventListener('click', startLearningQuiz);
      if (progress) progress.addEventListener('click', showLearningProgress);
    }

    function endpointForConversation(conversationId) {
      return conversationsEndpoint + encodeURIComponent(conversationId) + '/';
    }

    function renderHistory(items) {
      historyList.replaceChildren();
      if (!items.length) {
        const empty = document.createElement('p');
        empty.className = 'kc-chatbot__history-empty';
        empty.textContent = 'No saved conversations yet.';
        historyList.appendChild(empty);
        return;
      }

      items.forEach(function (item) {
        const row = document.createElement('div');
        row.className = 'kc-chatbot__history-row';
        const openButton = document.createElement('button');
        openButton.type = 'button';
        openButton.className = 'kc-chatbot__history-item';
        openButton.textContent = item.title || 'Conversation';
        openButton.title = item.title || 'Conversation';
        openButton.setAttribute('aria-current', String(Number(item.id) === Number(activeConversationId)));
        openButton.addEventListener('click', function () {
          fetch(endpointForConversation(item.id), { credentials: 'same-origin' })
            .then(parseResponse)
            .then(function (data) {
              const saved = data.conversation;
              activeConversationId = saved.id;
              messages.replaceChildren();
              saved.messages.forEach(function (message) {
                appendMessage(message.content, message.role === 'user');
              });
              if (!saved.messages.length) resetMessages();
              historyPanel.hidden = true;
              historyToggle.setAttribute('aria-expanded', 'false');
              renderHistory(items);
            })
            .catch(showRequestError);
        });

        const deleteButton = document.createElement('button');
        deleteButton.type = 'button';
        deleteButton.className = 'kc-chatbot__history-delete';
        deleteButton.setAttribute('aria-label', 'Delete conversation');
        deleteButton.title = 'Delete conversation';
        deleteButton.innerHTML = '<i class="bi bi-trash3" aria-hidden="true"></i>';
        deleteButton.addEventListener('click', function () {
          if (!window.confirm('Delete this saved conversation?')) return;
          fetch(endpointForConversation(item.id), {
            method: 'DELETE',
            credentials: 'same-origin',
            headers: { 'X-CSRFToken': csrfToken }
          })
            .then(parseResponse)
            .then(function () {
              if (Number(activeConversationId) === Number(item.id)) {
                activeConversationId = null;
                resetMessages();
              }
              return loadConversations();
            })
            .catch(showRequestError);
        });

        row.appendChild(openButton);
        row.appendChild(deleteButton);
        historyList.appendChild(row);
      });
    }

    function loadConversations() {
      if (!isAuthenticated) {
        historyPanel.hidden = true;
        return Promise.resolve([]);
      }
      return fetch(conversationsEndpoint, { credentials: 'same-origin' })
        .then(parseResponse)
        .then(function (data) {
          renderHistory(data.conversations || []);
          return data.conversations || [];
        });
    }

    function loadMostRecentConversation() {
      if (!isAuthenticated) return Promise.resolve([]);
      loadConversations()
        .then(function (items) {
          if (!items.length) return;
          return fetch(endpointForConversation(items[0].id), { credentials: 'same-origin' })
            .then(parseResponse)
            .then(function (data) {
              const saved = data.conversation;
              activeConversationId = saved.id;
              messages.replaceChildren();
              saved.messages.forEach(function (message) {
                appendMessage(message.content, message.role === 'user');
              });
              if (!saved.messages.length) resetMessages();
              loadConversations();
            });
        })
        .catch(showRequestError);
    }

    function bindSuggestions() {
      messages.querySelectorAll('.kc-chatbot__suggestion').forEach(function (suggestion) {
        suggestion.addEventListener('click', function () {
          input.value = suggestion.textContent.trim();
          form.requestSubmit();
        });
      });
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
          error.data = data;
          throw error;
        }
        return data;
      });
    }

    function showRequestError(error) {
      if (error.data && error.data.conversation_id) {
        activeConversationId = error.data.conversation_id;
        loadConversations();
      }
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

    newChatButton.addEventListener('click', function () {
      activeConversationId = null;
      resetMessages();
      historyPanel.hidden = true;
      historyToggle.setAttribute('aria-expanded', 'false');
      input.focus();
    });

    historyToggle.addEventListener('click', function () {
      historyPanel.hidden = !historyPanel.hidden;
      historyToggle.setAttribute('aria-expanded', String(!historyPanel.hidden));
      if (!historyPanel.hidden) loadConversations().catch(showRequestError);
    });

    clearHistoryButton.addEventListener('click', function () {
      if (!window.confirm('Delete all your saved chatbot conversations? This cannot be undone.')) return;
      fetch(conversationsEndpoint, {
        method: 'DELETE',
        credentials: 'same-origin',
        headers: { 'X-CSRFToken': csrfToken }
      })
        .then(parseResponse)
        .then(function () {
          activeConversationId = null;
          resetMessages();
          return loadConversations();
        })
        .catch(showRequestError);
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
        if (activeConversationId) upload.append('conversation_id', activeConversationId);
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
            activeConversationId = data.conversation_id;
            return loadConversations();
          })
          .then(function () {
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
      setBusy(true);

      fetch(endpoint, {
        method: 'POST',
        credentials: 'same-origin',
        headers: {
          'Content-Type': 'application/json',
          'X-CSRFToken': csrfToken
        },
        body: JSON.stringify({ message: text, conversation_id: activeConversationId })
      })
        .then(parseResponse)
        .then(function (data) {
          if (typeof data.reply !== 'string' || !data.reply.trim()) {
            throw new Error('The assistant returned an invalid response.');
          }
          appendMessage(data.reply, false, data.download_url, data.download_label);
          activeConversationId = data.conversation_id;
          loadConversations();
          input.focus();
        })
        .catch(showRequestError)
        .finally(function () {
          setBusy(false);
          input.focus();
        });
    });

    bindSuggestions();
    bindLearningTools();
    loadMostRecentConversation();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initializeChatbot);
  } else {
    initializeChatbot();
  }
})();
