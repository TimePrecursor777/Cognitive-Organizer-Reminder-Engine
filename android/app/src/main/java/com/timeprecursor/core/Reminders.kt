package com.timeprecursor.core

import android.Manifest
import android.app.AlarmManager
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat
import androidx.work.Constraints
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.Worker
import androidx.work.WorkerParameters
import java.util.concurrent.TimeUnit

/** Reminders are set as alarms on the phone itself, so they still pop up when the PC is off. */
object Reminders {
    const val CHANNEL = "reminders"
    private const val MAX_ALARMS = 60

    fun ensureChannel(context: Context) {
        val nm = context.getSystemService(NotificationManager::class.java)
        if (nm.getNotificationChannel(CHANNEL) == null) {
            nm.createNotificationChannel(
                NotificationChannel(CHANNEL, "Reminders", NotificationManager.IMPORTANCE_HIGH).apply {
                    description = "CORE reminders for events and tasks"
                }
            )
        }
    }

    fun canBeExact(context: Context): Boolean =
        Build.VERSION.SDK_INT < Build.VERSION_CODES.S ||
            context.getSystemService(AlarmManager::class.java).canScheduleExactAlarms()

    private fun intent(context: Context, id: Int, title: String?, message: String?): PendingIntent {
        val i = Intent(context, ReminderReceiver::class.java)
            .putExtra("id", id).putExtra("title", title).putExtra("message", message)
        return PendingIntent.getBroadcast(
            context, id, i, PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )
    }

    /** Replace all scheduled alarms with the reminders in `state`. */
    fun schedule(context: Context, state: CoreState) {
        val store = CoreStore(context)
        val am = context.getSystemService(AlarmManager::class.java)
        for (old in store.scheduledIds) {
            old.toIntOrNull()?.let { am.cancel(intent(context, it, null, null)) }
        }
        val now = System.currentTimeMillis()
        val exact = canBeExact(context)
        val ids = mutableSetOf<String>()
        state.reminders
            .filter { it.at.toInstant().toEpochMilli() > now }
            .sortedBy { it.at }
            .take(MAX_ALARMS)
            .forEach { r ->
                val id = r.key.hashCode()
                val at = r.at.toInstant().toEpochMilli()
                val pi = intent(context, id, r.title, r.message)
                if (exact) am.setExactAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, at, pi)
                else am.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, at, pi)
                ids += id.toString()
            }
        store.scheduledIds = ids
    }

    fun show(context: Context, id: Int, title: String, message: String) {
        if (Build.VERSION.SDK_INT >= 33 &&
            ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
        ) return
        ensureChannel(context)
        val open = PendingIntent.getActivity(
            context, 0, Intent(context, MainActivity::class.java),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )
        val n = NotificationCompat.Builder(context, CHANNEL)
            .setSmallIcon(R.drawable.ic_notify)
            .setContentTitle("CORE: $title")
            .setContentText(message)
            .setStyle(NotificationCompat.BigTextStyle().bigText(message))
            .setPriority(NotificationCompat.PRIORITY_HIGH)
            .setCategory(NotificationCompat.CATEGORY_REMINDER)
            .setContentIntent(open)
            .setAutoCancel(true)
            .build()
        NotificationManagerCompat.from(context).notify(id, n)
    }
}

class ReminderReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        Reminders.show(
            context,
            intent.getIntExtra("id", 0),
            intent.getStringExtra("title") ?: "Reminder",
            intent.getStringExtra("message") ?: "",
        )
    }
}

/** After a restart (or when exact alarms are allowed), put the alarms back and fetch fresh data. */
class BootReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        Reminders.schedule(context, CoreStore(context).view())
        Background.start(context)
    }
}

class SyncWorker(context: Context, params: WorkerParameters) : Worker(context, params) {
    override fun doWork(): Result {
        Sync.run(applicationContext)
        return Result.success()
    }
}

object Background {
    private val online = Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build()

    /** Check in with CORE about every 15 minutes (Android's shortest repeat). */
    fun start(context: Context) {
        val work = PeriodicWorkRequestBuilder<SyncWorker>(15, TimeUnit.MINUTES).setConstraints(online).build()
        WorkManager.getInstance(context)
            .enqueueUniquePeriodicWork("core-sync", ExistingPeriodicWorkPolicy.KEEP, work)
    }

    /** Sync soon, e.g. right after a change made while offline, once the phone is online. */
    fun soon(context: Context) {
        val work = OneTimeWorkRequestBuilder<SyncWorker>().setConstraints(online).build()
        WorkManager.getInstance(context).enqueue(work)
    }
}
