"""Agenda: recordatorios con fecha, y el día que se manda solo por Telegram.

Un paquete y no un archivo porque tiene tres piezas que no se mezclan: el
servicio que lee y escribe las filas, los comandos del bot y el hilo que manda la
agenda a su hora. El módulo sólo las enchufa al shell (ADR 003).
"""
