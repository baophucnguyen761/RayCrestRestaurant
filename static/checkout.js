
/* =========================================================
   RAYCREST RESTAURANT
   SMART CHECKOUT
========================================================= */

document.addEventListener("DOMContentLoaded", function () {

    const form = document.getElementById("checkoutForm");

    if (!form) return;


    /* =====================================================
       ELEMENTS
    ===================================================== */

    const productButtons = form.querySelectorAll(
        ".checkout-product"
    );

    const filterButtons = form.querySelectorAll(
        ".filter-btn"
    );

    const paymentButtons = form.querySelectorAll(
        ".payment-option"
    );

    const cart = document.getElementById("checkoutCart");

    const clearCart = document.getElementById("clearCart");

    const restaurantTotal = document.getElementById(
        "restaurantTotal"
    );

    const profitTotal = document.getElementById(
        "profitTotal"
    );

    const checkoutTotal = document.getElementById(
        "checkoutTotal"
    );

    const cartItemCount = document.getElementById(
        "cartItemCount"
    );

    const submitTotal = document.getElementById(
        "submitTotal"
    );

    const checkoutSubmit = document.getElementById(
        "checkoutSubmit"
    );

    const paymentMethod = document.getElementById(
        "paymentMethod"
    );


    /* =====================================================
       PRODUCT DATA
    ===================================================== */

    const products = {};

    const quantities = {};

    const emptyCartHTML = cart.innerHTML;

    const MAX_QUANTITY = 1000000;


    productButtons.forEach(button => {

        const id = button.dataset.product;

        products[id] = {

            id: id,

            name: button.dataset.name,

            category: button.dataset.category,

            price: Number(button.dataset.price),

            cost: Number(button.dataset.cost),

            button: button

        };

        quantities[id] = 0;

    });


    /* =====================================================
       FORMAT MONEY
    ===================================================== */

    function formatMoney(amount) {

        return "$" + Number(amount).toLocaleString("en-US");

    }


    /* =====================================================
       NORMALIZE QUANTITY
    ===================================================== */

    function normalizeQuantity(value) {

        const number = Number(value);

        if (!Number.isFinite(number)) {

            return 0;

        }

        return Math.min(
            MAX_QUANTITY,
            Math.max(0, Math.floor(number))
        );

    }


    /* =====================================================
       UPDATE PRODUCT CARDS
    ===================================================== */

    function updateProductCards() {

        Object.values(products).forEach(product => {

            const id = product.id;

            const quantity = quantities[id];

            const selectedBadge = document.getElementById(
                "selected_" + id
            );

            product.button.classList.toggle(
                "selected",
                quantity > 0
            );

            product.button.setAttribute(
                "aria-pressed",
                String(quantity > 0)
            );

            if (selectedBadge) {

                selectedBadge.hidden = quantity === 0;

                selectedBadge.textContent =
                    "×" + quantity.toLocaleString("en-US");

            }

        });

    }


    /* =====================================================
       SYNC HIDDEN INPUTS
    ===================================================== */

    function syncHiddenInputs() {

        Object.keys(quantities).forEach(id => {

            const input = document.getElementById(
                "qty_" + id
            );

            if (input) {

                input.value = quantities[id];

            }

        });

    }


    /* =====================================================
       CALCULATE TOTALS
    ===================================================== */

    function updateTotals() {

        let total = 0;

        let restaurant = 0;

        let itemCount = 0;


        Object.values(products).forEach(product => {

            const quantity = quantities[product.id];

            total += quantity * product.price;

            restaurant += quantity * product.cost;

            itemCount += quantity;

        });


        const profit = total - restaurant;


        restaurantTotal.textContent =
            formatMoney(restaurant);

        profitTotal.textContent =
            formatMoney(profit);

        checkoutTotal.textContent =
            formatMoney(total);

        submitTotal.textContent =
            formatMoney(total);

        cartItemCount.textContent =
            itemCount.toLocaleString("en-US") +
            " sản phẩm";


        /*
         * Keep submit disabled until backend
         * integration is completed.
         */

        checkoutSubmit.disabled = itemCount === 0;

        clearCart.disabled = itemCount === 0;

    }


    /* =====================================================
       CREATE CART ITEM
    ===================================================== */

    function createCartItem(product) {

        const id = product.id;

        const quantity = quantities[id];

        const item = document.createElement("div");

        item.className = "cart-item";

        item.dataset.cartItem = id;


        item.innerHTML = `

            <div class="cart-item-top">

                <strong class="cart-item-name"></strong>

                <strong class="cart-item-total">
                    ${formatMoney(quantity * product.price)}
                </strong>

            </div>


            <div class="cart-item-bottom">

                <span class="cart-unit-price">
                    ${formatMoney(product.price)} / món
                </span>


                <div class="cart-quantity">

                    <button
                        type="button"
                        class="qty-btn"
                        data-action="decrease"
                        data-id="${id}"
                        aria-label="Giảm số lượng"
                    >
                        −
                    </button>


                    <input
                        type="number"
                        class="cart-qty-input"
                        data-id="${id}"
                        value="${quantity}"
                        min="0"
                        max="${MAX_QUANTITY}"
                        step="1"
                        inputmode="numeric"
                        aria-label="Số lượng"
                    >


                    <button
                        type="button"
                        class="qty-btn"
                        data-action="increase"
                        data-id="${id}"
                        aria-label="Tăng số lượng"
                    >
                        +
                    </button>


                    <button
                        type="button"
                        class="cart-remove-btn"
                        data-action="remove"
                        data-id="${id}"
                        title="Xóa sản phẩm"
                        aria-label="Xóa sản phẩm"
                    >

                        <svg
                            width="16"
                            height="16"
                            viewBox="0 0 24 24"
                            fill="none"
                            stroke="currentColor"
                            stroke-width="1.7"
                            stroke-linecap="round"
                            stroke-linejoin="round"
                        >

                            <path d="M3 6h18"/>
                            <path d="M8 6V4h8v2"/>
                            <path d="M19 6l-1 14H6L5 6"/>
                            <path d="M10 10v6"/>
                            <path d="M14 10v6"/>

                        </svg>

                    </button>

                </div>

            </div>

        `;


        item.querySelector(
            ".cart-item-name"
        ).textContent = product.name;


        return item;

    }


    /* =====================================================
       RENDER CART
    ===================================================== */

    function renderCart() {

        const selectedProducts = Object.values(
            products
        ).filter(product => {

            return quantities[product.id] > 0;

        });


        if (selectedProducts.length === 0) {

            cart.innerHTML = emptyCartHTML;

            return;

        }


        cart.innerHTML = "";


        selectedProducts.forEach(product => {

            cart.appendChild(
                createCartItem(product)
            );

        });

    }


    /* =====================================================
       UPDATE EVERYTHING
    ===================================================== */

    function refreshCheckout(render = true) {

        updateProductCards();

        syncHiddenInputs();

        updateTotals();

        if (render) {

            renderCart();

        }

    }


    /* =====================================================
       SET PRODUCT QUANTITY
    ===================================================== */

    function setQuantity(id, value, render = true) {

        if (!Object.prototype.hasOwnProperty.call(
            quantities, id
        )) {

            return;

        }


        quantities[id] = normalizeQuantity(value);


        refreshCheckout(render);

    }


    /* =====================================================
       CLICK PRODUCT CARD
    ===================================================== */

    productButtons.forEach(button => {

        button.addEventListener("click", function () {

            const id = this.dataset.product;

            setQuantity(
                id,
                quantities[id] + 1
            );

        });

    });


    /* =====================================================
       CART BUTTONS
    ===================================================== */

    cart.addEventListener("click", function (event) {

        const button = event.target.closest(
            "button[data-action]"
        );

        if (!button) return;


        const id = button.dataset.id;

        const action = button.dataset.action;


        if (action === "increase") {

            setQuantity(id, quantities[id] + 1);

        }


        if (action === "decrease") {

            setQuantity(id, quantities[id] - 1);

        }


        if (action === "remove") {

            setQuantity(id, 0);

        }

    });


    /* =====================================================
       MANUAL QUANTITY INPUT
    ===================================================== */

    cart.addEventListener("input", function (event) {

        const input = event.target;

        if (!input.classList.contains(
            "cart-qty-input"
        )) {

            return;

        }


        const id = input.dataset.id;

        const quantity = normalizeQuantity(
            input.value
        );


        /*
         * Do not rebuild the cart while typing.
         * This prevents losing input focus.
         */

        setQuantity(id, quantity, false);


        const item = input.closest(".cart-item");

        const itemTotal = item.querySelector(
            ".cart-item-total"
        );


        itemTotal.textContent = formatMoney(
            quantity * products[id].price
        );

    });


    /* =====================================================
       FINALIZE MANUAL QUANTITY
    ===================================================== */

    cart.addEventListener("change", function (event) {

        const input = event.target;

        if (!input.classList.contains(
            "cart-qty-input"
        )) {

            return;

        }


        const id = input.dataset.id;

        const quantity = normalizeQuantity(
            input.value
        );


        setQuantity(id, quantity, false);

        input.value = quantity;


        if (quantity === 0) {

            renderCart();

        }

    });


    /* =====================================================
       PREVENT ENTER FROM SUBMITTING
    ===================================================== */

    cart.addEventListener("keydown", function (event) {

        if (
            event.key === "Enter" &&
            event.target.classList.contains(
                "cart-qty-input"
            )
        ) {

            event.preventDefault();

            event.target.blur();

        }

    });


    /* =====================================================
       SELECT QUANTITY ON FOCUS
    ===================================================== */

    cart.addEventListener("focusin", function (event) {

        if (event.target.classList.contains(
            "cart-qty-input"
        )) {

            event.target.select();

        }

    });


    /* =====================================================
       CLEAR CART
    ===================================================== */

    clearCart.addEventListener("click", function () {

        Object.keys(quantities).forEach(id => {

            quantities[id] = 0;

        });


        refreshCheckout();

    });


    /* =====================================================
       CATEGORY FILTERS
    ===================================================== */

    filterButtons.forEach(button => {

        button.addEventListener("click", function () {

            const filter = this.dataset.filter;


            filterButtons.forEach(btn => {

                const active = btn === this;

                btn.classList.toggle(
                    "active",
                    active
                );

                btn.setAttribute(
                    "aria-pressed",
                    String(active)
                );

            });


            productButtons.forEach(product => {

                const category =
                    product.dataset.category;

                product.hidden = !(
                    filter === "all" ||
                    filter === category
                );

            });

        });

    });


    /* =====================================================
       PAYMENT METHOD
    ===================================================== */

    paymentButtons.forEach(button => {

        button.addEventListener("click", function () {

            const method = this.dataset.payment;


            paymentMethod.value = method;


            paymentButtons.forEach(btn => {

                const active = btn === this;

                btn.classList.toggle(
                    "active",
                    active
                );

                btn.setAttribute(
                    "aria-pressed",
                    String(active)
                );

            });

        });

    });


    
    /* =====================================================
    FORM SUBMIT PROTECTION
    ===================================================== */

    let isSubmitting = false;

    form.addEventListener("submit", function (event) {

        const totalQuantity = Object.values(
            quantities
        ).reduce((total, quantity) => {

            return total + quantity;

        }, 0);


        if (totalQuantity <= 0) {

            event.preventDefault();

            return;

        }


        if (isSubmitting) {

            event.preventDefault();

            return;

        }


        syncHiddenInputs();

        isSubmitting = true;

        checkoutSubmit.disabled = true;

        checkoutSubmit.querySelector(
            "span"
        ).textContent = "Đang lưu đơn hàng...";

    });



    /* =====================================================
       INITIALIZE CHECKOUT
    ===================================================== */

    refreshCheckout();

});
