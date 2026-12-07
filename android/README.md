# CORE Android app

A phone companion for CORE. It pairs with CORE on your PC, shows your tasks and the next
7 days of events, lets you add and tick off tasks, and pops up reminders by itself, even
while the PC is off or out of reach (it keeps a copy and sends your changes later).

## Get the app onto your phone

GitHub builds the app for you every time this folder changes.

1. On GitHub, open the repo's **Actions** tab, click the newest green **Android app** run,
   and under **Artifacts** download **CORE-android-app**. Unzip it to get `CORE.apk`.
2. Put `CORE.apk` on your phone (Google Drive, a USB cable, or email it to yourself).
3. On the phone, tap the file. Android asks to allow installing from that app: allow it,
   then tap **Install**. (Play Protect may warn about an unknown app; choose **Install anyway**.)

## Pair it

1. On the PC, start CORE (tray or panel). Open the panel, go to the **Routines** tab, and press
   **Pair a phone**. Windows may ask whether Python can use the network: tick **Private networks**
   and allow it.
2. In the app, type the **At home** address and the **Code**, then tap **Connect**.
   Your phone must be on the same Wi-Fi as the PC.

## Away from home: Tailscale

Install **Tailscale** on the PC and on the phone and sign in to the same account on both.
The panel then also shows an **Away (Tailscale)** address. Unpair in the app (gear icon) and
connect again using that address: it works at home too, so you only need that one.

## For later: opening it in Android Studio

This folder is a normal Android Studio project (Kotlin + Jetpack Compose). Open the
`android` folder itself in Android Studio, not the repo root.
