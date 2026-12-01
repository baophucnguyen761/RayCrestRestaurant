
/* ==================================================
   RAYCREST AI CHATBOT
================================================== */

document.addEventListener("DOMContentLoaded", function () {

    const chatbot = document.getElementById("rc-chatbot");

    if (!chatbot) return;

    const toggleBtn = document.getElementById("rc-chat-toggle");
    const closeBtn = document.getElementById("rc-chat-close");
    const resetBtn = document.getElementById("rc-chat-reset");

    const messages = document.getElementById("rc-chat-messages");
    const form = document.getElementById("rc-chat-form");
    const input = document.getElementById("rc-chat-input");
    const sendBtn = document.getElementById("rc-chat-send");

    const suggestionBtns = chatbot.querySelectorAll(
        ".rc-suggestion-btn"
    );

    let history = [];
    let isLoading = false;

    const MAX_HISTORY = 10;
    const MAX_MESSAGE_LENGTH = 1000;

    const WELCOME_MESSAGE =
        "Xin chào! 👋\n\n" +
        "Mình là RayCrest AI, trợ lý ảo của RayCrest Restaurant.\n\n" +
        "Mình có thể giúp bạn về Combo, giá bán, nguyên liệu, " +
        "cách ghi Bill và quy định nhà hàng.\n\n" +
        "Bạn cần mình hỗ trợ gì hôm nay?";


    /* ==================================================
       ICONS
    ================================================== */

    const BOT_ICON = `
        <svg xmlns="http://www.w3.org/2000/svg"
             width="24"
             height="24"
             viewBox="0 0 24 24"
             fill="none"
             stroke="currentColor"
             stroke-width="1.8"
             stroke-linecap="round"
             stroke-linejoin="round">

            <path d="M12 8V4H8"/>
            <rect x="4" y="8" width="16" height="12" rx="2"/>
            <path d="M2 14h2"/>
            <path d="M20 14h2"/>
            <path d="M9 13v2"/>
            <path d="M15 13v2"/>

        </svg>
    `;


    /* ==================================================
       OPEN / CLOSE CHATBOT
    ================================================== */

    function openChat() {

        chatbot.classList.add("is-open");

        toggleBtn.setAttribute("aria-expanded", "true");

        scrollToBottom();

        if (window.innerWidth > 480) {
            input.focus();
        }
    }

    function closeChat() {

        chatbot.classList.remove("is-open");

        toggleBtn.setAttribute("aria-expanded", "false");
    }

    toggleBtn.addEventListener("click", function () {

        if (chatbot.classList.contains("is-open")) {
            closeChat();
        } else {
            openChat();
        }

    });

    if (closeBtn) {
        closeBtn.addEventListener("click", closeChat);
    }

    document.addEventListener("keydown", function (event) {

        if (
            event.key === "Escape" &&
            chatbot.classList.contains("is-open")
        ) {
            closeChat();
        }

    });


    /* ==================================================
       MESSAGE UTILITIES
    ================================================== */

    function scrollToBottom() {

        messages.scrollTop = messages.scrollHeight;
    }

    function getCurrentTime() {

        return new Date().toLocaleTimeString("vi-VN", {
            hour: "2-digit",
            minute: "2-digit"
        });
    }

    function createBotAvatar() {

        const avatar = document.createElement("div");

        avatar.className = "rc-message-avatar";
        avatar.innerHTML = BOT_ICON;

        return avatar;
    }


    /* ==================================================
       SAFE MESSAGE FORMATTING
    ================================================== */

    function formatMessage(text) {

        const fragment = document.createDocumentFragment();

        // Hỗ trợ chữ đậm và inline code.
        // Không render HTML trực tiếp từ Gemini.

        const parts = String(text).split(
            /(\*\*[\s\S]+?\*\*|`[^`\n]+`)/g
        );

        parts.forEach(function (part) {

            if (
                part.startsWith("**") &&
                part.endsWith("**") &&
                part.length > 4
            ) {

                const strong = document.createElement("strong");

                strong.textContent = part.slice(2, -2);

                fragment.appendChild(strong);

            } else if (
                part.startsWith("`") &&
                part.endsWith("`") &&
                part.length > 2
            ) {

                const code = document.createElement("code");

                code.textContent = part.slice(1, -1);

                fragment.appendChild(code);

            } else {

                fragment.appendChild(
                    document.createTextNode(part)
                );

            }

        });

        return fragment;
    }


    /* ==================================================
       ADD MESSAGE
    ================================================== */

    function addMessage(role, text) {

        const message = document.createElement("div");

        message.className =
            "rc-message " + (role === "user" ? "user" : "bot");

        if (role !== "user") {
            message.appendChild(createBotAvatar());
        }

        const content = document.createElement("div");

        content.className = "rc-message-content";

        const bubble = document.createElement("div");

        bubble.className = "rc-message-bubble";

        if (role === "user") {

            bubble.textContent = text;

        } else {

            bubble.appendChild(formatMessage(text));

        }

        const time = document.createElement("div");

        time.className = "rc-message-time";
        time.textContent = getCurrentTime();

        content.appendChild(bubble);
        content.appendChild(time);

        message.appendChild(content);

        messages.appendChild(message);

        scrollToBottom();
    }


    /* ==================================================
       TYPING INDICATOR
    ================================================== */

    function showTyping() {

        hideTyping();

        const typingMessage = document.createElement("div");

        typingMessage.id = "rc-chat-typing";
        typingMessage.className = "rc-message bot";

        typingMessage.appendChild(createBotAvatar());

        const content = document.createElement("div");

        content.className = "rc-message-content";

        const bubble = document.createElement("div");

        bubble.className = "rc-message-bubble";

        const typing = document.createElement("div");

        typing.className = "rc-typing";

        for (let i = 0; i < 3; i++) {

            typing.appendChild(
                document.createElement("span")
            );

        }

        bubble.appendChild(typing);
        content.appendChild(bubble);
        typingMessage.appendChild(content);

        messages.appendChild(typingMessage);

        scrollToBottom();
    }

    function hideTyping() {

        const typing = document.getElementById("rc-chat-typing");

        if (typing) {
            typing.remove();
        }
    }


    /* ==================================================
       ERROR MESSAGE
    ================================================== */

    function showError(text) {

        const error = document.createElement("div");

        error.className = "rc-chat-error";
        error.textContent = text;

        messages.appendChild(error);

        scrollToBottom();
    }


    /* ==================================================
       LOADING STATE
    ================================================== */

    function setLoading(value) {

        isLoading = value;

        sendBtn.disabled = value;
        input.disabled = value;

        if (resetBtn) {
            resetBtn.disabled = value;
        }

        suggestionBtns.forEach(function (button) {

            button.disabled = value;

        });
    }


    /* ==================================================
       CONVERSATION HISTORY
    ================================================== */

    function addToHistory(role, text) {

        history.push({
            role: role,
            text: text
        });

        if (history.length > MAX_HISTORY) {

            history = history.slice(-MAX_HISTORY);

        }
    }


    /* ==================================================
       SEND MESSAGE TO GEMINI API
    ================================================== */

    async function sendMessage(text) {

        if (isLoading) return;

        const message = String(text || "").trim();

        if (!message) return;

        if (message.length > MAX_MESSAGE_LENGTH) {

            showError(
                "Câu hỏi không được vượt quá 1000 ký tự."
            );

            return;
        }

        // Lấy lịch sử trước khi thêm câu hỏi mới.
        const previousHistory = history.slice(-MAX_HISTORY);

        addMessage("user", message);

        input.value = "";
        resizeInput();

        setLoading(true);
        showTyping();

        const controller = new AbortController();

        const timeout = setTimeout(function () {

            controller.abort();

        }, 60000);

        try {

            const response = await fetch("/api/chatbot", {

                method: "POST",

                credentials: "same-origin",

                headers: {
                    "Content-Type": "application/json"
                },

                body: JSON.stringify({
                    message: message,
                    history: previousHistory
                }),

                signal: controller.signal

            });

            const data = await response.json().catch(
                function () {
                    return null;
                }
            );

            if (response.status === 401) {

                throw new Error(
                    "Phiên đăng nhập đã hết hạn. " +
                    "Vui lòng đăng nhập lại."
                );

            }

            if (
                !response.ok ||
                !data ||
                !data.success
            ) {

                throw new Error(
                    data && typeof data.error === "string"
                        ? data.error
                        : "RayCrest AI đang gặp sự cố. " +
                          "Vui lòng thử lại sau."
                );

            }

            if (
                typeof data.reply !== "string" ||
                !data.reply.trim()
            ) {

                throw new Error(
                    "RayCrest AI chưa thể trả lời câu hỏi này."
                );

            }

            const reply = data.reply.trim();

            hideTyping();

            addMessage("model", reply);

            addToHistory("user", message);
            addToHistory("model", reply);

        } catch (error) {

            hideTyping();

            if (error.name === "AbortError") {

                showError(
                    "AI phản hồi quá lâu. Vui lòng thử lại."
                );

            } else if (error instanceof TypeError) {

                showError(
                    "Không thể kết nối với RayCrest AI. " +
                    "Vui lòng kiểm tra kết nối mạng."
                );

            } else {

                showError(
                    error.message ||
                    "Đã xảy ra lỗi. Vui lòng thử lại."
                );

            }

            input.value = message;

        } finally {

            clearTimeout(timeout);

            hideTyping();
            setLoading(false);
            resizeInput();

            if (
                chatbot.classList.contains("is-open") &&
                window.innerWidth > 480
            ) {

                input.focus();

            }

        }
    }


    /* ==================================================
       AUTO RESIZE INPUT
    ================================================== */

    function resizeInput() {

        input.style.height = "auto";

        input.style.height =
            Math.min(input.scrollHeight, 100) + "px";
    }

    input.addEventListener("input", resizeInput);


    /* ==================================================
       SUBMIT MESSAGE
    ================================================== */

    form.addEventListener("submit", function (event) {

        event.preventDefault();

        sendMessage(input.value);

    });


    /* ==================================================
       ENTER TO SEND
       SHIFT + ENTER TO NEW LINE
    ================================================== */

    input.addEventListener("keydown", function (event) {

        if (
            event.key === "Enter" &&
            !event.shiftKey &&
            !event.isComposing
        ) {

            event.preventDefault();

            sendMessage(input.value);

        }

    });


    /* ==================================================
       QUICK QUESTIONS
    ================================================== */

    suggestionBtns.forEach(function (button) {

        button.addEventListener("click", function () {

            const question = button.dataset.question;

            if (question) {
                sendMessage(question);
            }

        });

    });


    /* ==================================================
       RESET CONVERSATION
    ================================================== */

    function resetChat() {

        if (isLoading) return;

        history = [];

        messages.replaceChildren();

        const date = document.createElement("div");

        date.className = "rc-chat-date";
        date.textContent = "Hôm nay";

        messages.appendChild(date);

        input.value = "";

        addMessage("model", WELCOME_MESSAGE);

        resizeInput();
    }

    if (resetBtn) {

        resetBtn.addEventListener("click", function () {

            if (isLoading) return;

            if (
                history.length > 0 &&
                !window.confirm(
                    "Bạn có muốn xóa cuộc trò chuyện hiện tại?"
                )
            ) {

                return;

            }

            resetChat();

        });

    }


    /* ==================================================
       INITIALIZE CHATBOT
    ================================================== */

    resetChat();

});
