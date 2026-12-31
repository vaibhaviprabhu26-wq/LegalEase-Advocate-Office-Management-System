/*=========================================
        FORGOT PASSWORD - JAVASCRIPT
=========================================*/


/*=========================================
        ELEMENTS
=========================================*/

const form = document.getElementById("forgotForm");
const email = document.getElementById("email");
const error = document.getElementById("emailError");
const button = document.querySelector("#forgotForm button");


/*=========================================
        EMAIL PATTERN
=========================================*/

const emailPattern = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;


/*=========================================
        FORM SUBMIT
=========================================*/

form.addEventListener("submit", function (e) {

    const value = email.value.trim();


    /* Empty Email */

    if (value === "") {

        e.preventDefault();

        showError("Email Address is required.");

        return;
    }


    /* Invalid Email */

    if (!emailPattern.test(value)) {

        e.preventDefault();

        showError("Enter a valid Email Address.");

        return;
    }


    /* Valid Email */

    clearError();


    /*
        IMPORTANT:

        Do NOT use e.preventDefault() here.

        Flask will receive the POST request
        and check the email in MongoDB.
    */


    button.innerHTML =
        '<i class="fa-solid fa-spinner fa-spin"></i> Verifying...';

    button.disabled = true;

});


/*=========================================
        LIVE EMAIL VALIDATION
=========================================*/

email.addEventListener("input", function () {

    const value = email.value.trim();


    /* Empty */

    if (value === "") {

        showError("Email Address is required.");

        return;
    }


    /* Invalid */

    if (!emailPattern.test(value)) {

        showError("Enter a valid Email Address.");

        return;
    }


    /* Valid */

    clearError();

});


/*=========================================
        SHOW ERROR
=========================================*/

function showError(message) {

    error.innerHTML = message;

    error.style.display = "block";

    email.style.borderBottom = "2px solid #ff4b4b";

}


/*=========================================
        CLEAR ERROR
=========================================*/

function clearError() {

    error.innerHTML = "";

    error.style.display = "none";

    email.style.borderBottom = "2px solid #D4AF37";

}


/*=========================================
        EMAIL FOCUS
=========================================*/

email.addEventListener("focus", function () {

    email.style.borderBottom = "2px solid #D4AF37";

});


/*=========================================
        RIPPLE EFFECT
=========================================*/

button.addEventListener("click", function (e) {

    let ripple = document.createElement("span");

    ripple.classList.add("ripple");

    this.appendChild(ripple);


    const rect = this.getBoundingClientRect();

    const x = e.clientX - rect.left;
    const y = e.clientY - rect.top;


    ripple.style.left = x + "px";
    ripple.style.top = y + "px";


    setTimeout(function () {

        ripple.remove();

    }, 600);

});


/*=========================================
        ENTER KEY
=========================================*/

email.addEventListener("keydown", function (e) {

    if (e.key === "Enter") {

        e.preventDefault();

        form.requestSubmit();

    }

});


/*=========================================
        PREVENT DOUBLE SUBMIT
=========================================*/

let submitted = false;

form.addEventListener("submit", function (e) {

    if (submitted) {

        e.preventDefault();

        return;
    }

    const value = email.value.trim();


    if (value !== "" && emailPattern.test(value)) {

        submitted = true;

    }

});


/*=========================================
        END
=========================================*/